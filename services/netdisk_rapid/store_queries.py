from __future__ import annotations

import json
from typing import Any, Literal

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.task_store import TASK_LIST_ORDERS, TaskStatusFilter, _positive_int, _status_filter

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


def _status_clause(status: TaskStatusFilter) -> tuple[str | None, tuple[object, ...]]:
    wanted = _status_filter(status)
    if wanted is None:
        return None, ()
    if not wanted:
        return "0", ()
    values = tuple(sorted(wanted))
    return f"{STATUS} IN ({', '.join('?' for _ in values)})", values


async def query_page(
    conn: Any,
    *,
    kind: Literal["task", "batch"],
    limit: int,
    cursor: str | None,
    status: TaskStatusFilter,
    order: str = "asc",
    cursor_before_filter: bool = False,
):
    """按 (created_at, key) 分页。

    cursor_before_filter=True：在全量里定位 cursor 再按状态筛（任务列表的语义）；
    False：只在命中筛选的记录里找 cursor，找不到就从头开始（批次列表的历史语义）。
    两种语义都和对应的内存实现保持一致。
    """
    if order not in TASK_LIST_ORDERS:
        raise NetdiskRapidError("VALIDATION_ERROR", f"unknown task list order: {order}")
    limit = _positive_int(limit)
    where = ["kind = ?"]
    params: list[object] = [kind]
    status_sql, status_params = _status_clause(status)
    if status_sql is not None:
        where.append(status_sql)
        params.extend(status_params)
    if cursor is not None:
        anchor_where, anchor_params = (["kind = ?"], [kind]) if cursor_before_filter else (where, params)
        anchor_query = await conn.execute(
            f"SELECT {CREATED_ORDER} AS created_order FROM netdisk_rapid_kv WHERE {' AND '.join(anchor_where)} AND key = ?",
            (*anchor_params, cursor),
        )
        anchor = await anchor_query.fetchone()
        if anchor is not None:
            where.append(f"({CREATED_ORDER}, key) {'<' if order == 'desc' else '>'} (?, ?)")
            params.extend((anchor["created_order"], cursor))
    direction = "DESC" if order == "desc" else "ASC"
    query = await conn.execute(
        f"SELECT key, payload FROM netdisk_rapid_kv WHERE {' AND '.join(where)} ORDER BY {CREATED_ORDER} {direction}, key {direction} LIMIT ?",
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
