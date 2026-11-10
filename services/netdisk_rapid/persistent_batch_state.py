from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from services.netdisk_rapid.batch_state import batch_item_key, prepare_batch_item, summarize_batch, sync_batch_item
from services.netdisk_rapid.models import BatchItemRecord, BatchTaskRecord, TaskStatus, TransferTaskRecord
from services.netdisk_rapid.task_store import _sanitize_batch_item

if TYPE_CHECKING:
    from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore


async def upsert_batch_item(store: PersistentNetdiskRapidStore, record: BatchItemRecord) -> BatchItemRecord:
    _, changed = await _mutate_batch(store, record.batch_id, item=record, require_batch=False)
    return changed[0]


async def sync_batch_child(store: PersistentNetdiskRapidStore, record: TransferTaskRecord) -> BatchTaskRecord | None:
    if not record.batch_id:
        return None
    batch, _ = await _mutate_batch(store, record.batch_id, sync_task_id=record.task_id, require_batch=False)
    return batch


async def recompute_batch(store: PersistentNetdiskRapidStore, batch_id: str, *, include_status: bool) -> BatchTaskRecord:
    batch, _ = await _mutate_batch(store, batch_id, include_status=include_status)
    assert batch is not None
    return batch


async def reset_retryable_batch_children(store: PersistentNetdiskRapidStore, batch_id: str) -> tuple[BatchItemRecord, ...]:
    _, changed = await _mutate_batch(store, batch_id, reset_retryable=True, include_status=False)
    return changed


async def list_batch_items(conn: Any, batch_id: str) -> tuple[BatchItemRecord, ...]:
    from services.netdisk_rapid.persistent_store import _decode_batch_item

    cursor = await conn.execute(
        "SELECT payload FROM netdisk_rapid_kv WHERE kind = 'batch_item' AND json_extract(payload, '$.batch_id') = ?",
        (batch_id,),
    )
    records = (_decode_batch_item(json.loads(row["payload"])) for row in await cursor.fetchall())
    return tuple(sorted(records, key=lambda record: (record.created_at, record.source_identity)))


async def _mutate_batch(
    store: PersistentNetdiskRapidStore,
    batch_id: str,
    *,
    item: BatchItemRecord | None = None,
    sync_task_id: str | None = None,
    reset_retryable: bool = False,
    include_status: bool = True,
    require_batch: bool = True,
) -> tuple[BatchTaskRecord | None, tuple[BatchItemRecord, ...]]:
    from services.netdisk_rapid.persistent_store import _batch_item_key_text, _decode_batch, _decode_task

    # The writer transaction covers the reads as well as both child and batch
    # writes, including writers using another store instance or process.
    async with store._lock_for(f"batch:{batch_id}"), store._connection() as conn:
        await conn.execute("BEGIN IMMEDIATE")
        payload = await _get(conn, "batch", batch_id)
        if payload is None and require_batch:
            raise KeyError(batch_id)
        batch = _decode_batch(payload) if payload is not None else None
        items = {batch_item_key(record): record for record in await list_batch_items(conn, batch_id)}
        changed: list[BatchItemRecord] = []
        if item is not None:
            current = items.get(batch_item_key(item))
            task = None
            if current is None and item.task_id and item.status is TaskStatus.PENDING:
                task_payload = await _get(conn, "task", item.task_id)
                task = _decode_task(task_payload) if task_payload is not None else None
            changed.append(_sanitize_batch_item(prepare_batch_item(item, current, task)))
        elif sync_task_id is not None:
            task_payload = await _get(conn, "task", sync_task_id)
            task = _decode_task(task_payload) if task_payload is not None else None
            if task is None or task.batch_id != batch_id:
                await conn.commit()
                return None, ()
            changed.extend(sync_batch_item(record, task) for record in items.values() if record.task_id == sync_task_id)
        elif reset_retryable:
            now = datetime.now(UTC)
            changed.extend(
                replace(record, status=TaskStatus.PENDING, error_code=None, error_message=None, updated_at=now)
                for record in items.values()
                if record.status in {TaskStatus.FAILED, TaskStatus.CANCELLED}
            )
        for record in changed:
            items[batch_item_key(record)] = record
            await _put(conn, "batch_item", _batch_item_key_text(*batch_item_key(record)), record)
        if batch is not None:
            batch = summarize_batch(batch, tuple(items.values()), include_status=include_status)
            await _put(conn, "batch", batch_id, batch)
        await conn.commit()
        if batch is not None:
            store._batches[batch_id] = batch
        store._batch_items.update(items)
        return batch, tuple(changed)


async def _get(conn: Any, kind: str, key: str) -> dict[str, Any] | None:
    cursor = await conn.execute("SELECT payload FROM netdisk_rapid_kv WHERE kind = ? AND key = ?", (kind, key))
    row = await cursor.fetchone()
    return json.loads(row["payload"]) if row is not None else None


async def _put(conn: Any, kind: str, key: str, record: Any) -> None:
    from services.netdisk_rapid.persistent_store import _encode

    await conn.execute(
        "INSERT OR REPLACE INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
        (kind, key, json.dumps(_encode(record), ensure_ascii=False, sort_keys=True)),
    )
