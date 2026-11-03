from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from services.netdisk_rapid import persistent_store as persistent_module
from services.netdisk_rapid.models import (
    BatchExpansionStatus,
    BatchStatus,
    BatchTaskRecord,
    MaterialMode,
    SourceStage,
    TaskStatus,
    TransferMode,
    TransferTaskRecord,
)
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


def make_task(task_id, *, created_at=None, **fields):
    now = created_at or datetime(2026, 10, 26, tzinfo=UTC)
    return TransferTaskRecord(
        task_id,
        "share_url",
        "123_share",
        "synthetic-source",
        "/entry",
        "115_normal",
        "0",
        TransferMode.REJECT,
        MaterialMode.REJECT,
        SourceStage.NATIVE,
        fields.pop("status", TaskStatus.PENDING),
        now,
        now,
        **fields,
    )


def make_batch(batch_id, *, created_at=None, status=BatchStatus.PENDING):
    now = created_at or datetime(2026, 10, 26, tzinfo=UTC)
    return BatchTaskRecord(batch_id, status, BatchExpansionStatus.PENDING, "115_normal", "0", "/entry", now, now)


@pytest.mark.parametrize("kind", ["task", "batch"])
async def test_sqlite_pagination_decodes_only_requested_page(tmp_path, monkeypatch, kind):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    creator = store.create_task if kind == "task" else store.create_batch
    factory = make_task if kind == "task" else make_batch
    for index in range(41):
        await creator(factory(f"record-{index:03d}"))
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    original = getattr(persistent_module, f"_decode_{kind}")
    decoded = []

    def recording_decoder(payload):
        decoded.append(payload[f"{kind}_id"])
        return original(payload)

    monkeypatch.setattr(persistent_module, f"_decode_{kind}", recording_decoder)
    lister = store.list_tasks if kind == "task" else store.list_batches
    rows, cursor = await lister(limit=3, cursor="record-029", status="pending")
    assert [getattr(row, f"{kind}_id") for row in rows] == ["record-030", "record-031", "record-032"]
    assert cursor == "record-032"
    assert decoded == ["record-030", "record-031", "record-032"]


@pytest.mark.parametrize("kind", ["task", "batch"])
async def test_sqlite_matches_memory_time_order_filters_and_cursor_boundaries(tmp_path, kind):
    memory = AsyncInMemoryNetdiskRapidStore()
    persistent = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    now = datetime(2026, 10, 26, 12, 0, 0, tzinfo=UTC)
    factory = make_task if kind == "task" else make_batch
    status = TaskStatus.FAILED if kind == "task" else BatchStatus.FAILED
    records = [
        factory("z", created_at=now - timedelta(microseconds=1)),
        factory("y", created_at=now),
        factory("x", created_at=now + timedelta(microseconds=1)),
        factory("a", created_at=(now + timedelta(microseconds=2)).astimezone(timezone(timedelta(hours=8)))),
        factory("b", created_at=now + timedelta(microseconds=2)),
        factory("failed", created_at=now + timedelta(seconds=1), status=status),
    ]
    for store in (memory, persistent):
        creator = store.create_task if kind == "task" else store.create_batch
        for record in reversed(records):
            await creator(record)
    method = "list_tasks" if kind == "task" else "list_batches"
    for cursor, filter_status, limit in (
        (None, None, 3),
        ("x", None, 2),
        ("b", "pending", 4),
        ("missing", None, 2),
        ("failed", "pending", 2),
        (None, "failed", 1),
    ):
        expected = await getattr(memory, method)(limit=limit, cursor=cursor, status=filter_status)
        actual = await getattr(persistent, method)(limit=limit, cursor=cursor, status=filter_status)
        assert actual == expected
    if kind == "task":
        await memory.delete_task("x")
        await persistent.delete_task("x")
        assert await persistent.list_tasks(limit=2, cursor="x", status=None) == await memory.list_tasks(limit=2, cursor="x", status=None)


@pytest.mark.parametrize("persistent", [False, True])
async def test_batch_identity_lookup_does_not_scan_task_pages(tmp_path, persistent):
    base_store = PersistentNetdiskRapidStore if persistent else AsyncInMemoryNetdiskRapidStore

    class ObservedStore(base_store):
        page_reads = 0

        async def list_tasks(self, **kwargs):
            self.page_reads += 1
            return await super().list_tasks(**kwargs)

    store = ObservedStore(tmp_path / "runtime.db") if persistent else ObservedStore()
    matching = make_task("selected", batch_id="batch-1")
    await store.create_task(replace(matching, task_id="other-batch", batch_id="batch-2"))
    await store.create_task(replace(matching, task_id="other-cid", target_cid="3"))
    await store.create_task(replace(matching, task_id="other-source", source_identity="other"))
    await store.create_task(matching)
    await store.create_task(replace(matching, task_id="zz-duplicate"))
    service = NetdiskRapidTaskService(store=store)
    actual = await service._find_existing_batch_task("batch-1", "synthetic-source", "115_normal", "0")
    assert actual == matching
    assert await service._find_existing_batch_task("batch-1", "missing", "115_normal", "0") is None
    assert store.page_reads == 0
