from __future__ import annotations

import json
from typing import Any, Literal

from services.netdisk_rapid.task_store import _positive_int

_CREATED = "json_extract(payload, '$.created_at')"
_OFFSET = f"CASE WHEN substr({_CREATED}, -6, 1) IN ('+', '-') THEN substr({_CREATED}, -6) ELSE '' END"
_SUFFIX_LENGTH = f"CASE WHEN substr({_CREATED}, -6, 1) IN ('+', '-') THEN 6 WHEN substr({_CREATED}, -1) = 'Z' THEN 1 ELSE 0 END"
_FRACTION = f"substr({_CREATED}, 21, length({_CREATED}) - 20 - ({_SUFFIX_LENGTH}))"
# SQLite's date functions round fractional seconds. Split whole seconds and
# microseconds so adjacent tasks keep Python datetime ordering, including offsets.
CREATED_ORDER = (
    f"(CAST(strftime('%s', substr({_CREATED}, 1, 19) || ({_OFFSET})) AS INTEGER) * 1000000 + "
    f"CASE WHEN substr({_CREATED}, 20, 1) = '.' THEN CAST(substr({_FRACTION} || '000000', 1, 6) AS INTEGER) ELSE 0 END)"
)
STATUS = "json_extract(payload, '$.status')"
_IDENTITY_FIELDS = ("batch_id", "source_identity", "target_type", "target_cid")


async def initialize_query_indexes(conn: Any) -> None:
    await conn.execute(f"CREATE INDEX IF NOT EXISTS idx_netdisk_rapid_created ON netdisk_rapid_kv(kind, {CREATED_ORDER}, key)")
    await conn.execute(f"CREATE INDEX IF NOT EXISTS idx_netdisk_rapid_status_created ON netdisk_rapid_kv(kind, {STATUS}, {CREATED_ORDER}, key)")
    identity = ", ".join(f"json_extract(payload, '$.{field}')" for field in _IDENTITY_FIELDS)
    await conn.execute(f"CREATE INDEX IF NOT EXISTS idx_netdisk_rapid_task_identity ON netdisk_rapid_kv({identity}, {CREATED_ORDER}, key) WHERE kind = 'task'")


async def query_page(conn: Any, *, kind: Literal["task", "batch"], limit: int, cursor: str | None, status: str | None):
    limit = _positive_int(limit)
    where = ["kind = ?"]
    params: list[object] = [kind]
    if status is not None:
        where.append(f"{STATUS} = ?")
        params.append(status)
    if cursor is not None:
        anchor_query = await conn.execute(
            f"SELECT {CREATED_ORDER} AS created_order FROM netdisk_rapid_kv WHERE {' AND '.join(where)} AND key = ?",
            (*params, cursor),
        )
        anchor = await anchor_query.fetchone()
        if anchor is not None:
            where.append(f"({CREATED_ORDER}, key) > (?, ?)")
            params.extend((anchor["created_order"], cursor))
    query = await conn.execute(
        f"SELECT key, payload FROM netdisk_rapid_kv WHERE {' AND '.join(where)} ORDER BY {CREATED_ORDER}, key LIMIT ?",
        (*params, limit + 1),
    )
    rows = await query.fetchall()
    page = rows[:limit]
    next_cursor = str(page[-1]["key"]) if len(rows) > limit else None
    return tuple(json.loads(row["payload"]) for row in page), next_cursor


async def find_batch_task(conn: Any, *, batch_id: str, source_identity: str, target_type: str, target_cid: str):
    identity = " AND ".join(f"json_extract(payload, '$.{field}') = ?" for field in _IDENTITY_FIELDS)
    query = await conn.execute(
        f"SELECT payload FROM netdisk_rapid_kv WHERE kind = 'task' AND {identity} ORDER BY {CREATED_ORDER}, key LIMIT 1",
        (batch_id, source_identity, target_type, target_cid),
    )
    row = await query.fetchone()
    return json.loads(row["payload"]) if row is not None else None
