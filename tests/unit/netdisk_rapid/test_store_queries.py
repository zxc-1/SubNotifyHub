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


async def test_sqlite_task_pages_match_memory_for_desc_order_status_sets_and_cursor_outside_filter(tmp_path):
    # 任务列表的 SQL 分页要和内存实现逐页一致：最新在前、多状态筛选、cursor 指向不再命中筛选的任务。
    memory = AsyncInMemoryNetdiskRapidStore()
    persistent = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    now = datetime(2026, 10, 26, 12, 0, 0, tzinfo=UTC)
    statuses = [TaskStatus.SUCCESS, TaskStatus.FAILED, TaskStatus.CLEANED, TaskStatus.PENDING, TaskStatus.SUCCESS, TaskStatus.UPLOADING]
    for store in (memory, persistent):
        for index, status in enumerate(statuses):
            await store.create_task(make_task(f"t{index}", created_at=now + timedelta(seconds=index), status=status))
    for cursor, filter_status, order, limit in (
        (None, None, "desc", 2),
        ("t4", None, "desc", 2),
        (None, ("success", "cleaned"), "desc", 2),
        ("t4", ("success", "cleaned"), "desc", 1),
        ("t3", ("success", "cleaned"), "desc", 5),
        ("t3", ("success", "cleaned"), "asc", 5),
        (None, (), "desc", 5),
        ("missing", "success", "desc", 5),
    ):
        expected = await memory.list_tasks(limit=limit, cursor=cursor, status=filter_status, order=order)
        actual = await persistent.list_tasks(limit=limit, cursor=cursor, status=filter_status, order=order)
        assert actual == expected, (cursor, filter_status, order, limit)


async def test_sqlite_task_search_matches_memory_including_case_wildcards_and_counts(tmp_path):
    # 按名字搜索（q）：SQL 与内存逐页一致；只忽略 ASCII 大小写（和 SQLite lower() 一致），% _ 当普通字符。
    memory = AsyncInMemoryNetdiskRapidStore()
    persistent = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    now = datetime(2026, 10, 26, 12, 0, 0, tzinfo=UTC)
    rows = [
        ("t0", "/电影/Dune.Part.Two.2160p.mkv", TaskStatus.SUCCESS),
        ("t1", "/电影/dune.1984.mkv", TaskStatus.FAILED),
        ("t2", "/剧集/庆余年 第二季/第01集.mkv", TaskStatus.SUCCESS),
        ("t3", "/下载/100%_done.mkv", TaskStatus.PENDING),
        ("t4", "/下载/Ägypten.mkv", TaskStatus.SUCCESS),
        ("t5", "/下载/1000_done.mkv", TaskStatus.SUCCESS),
    ]
    for store in (memory, persistent):
        for index, (task_id, path, status) in enumerate(rows):
            await store.create_task(replace(make_task(task_id, created_at=now + timedelta(seconds=index), status=status), source_path=path))
    for q, filter_status, cursor, order in (
        ("DUNE", None, None, "desc"),
        ("dune", "success", None, "desc"),
        ("dune", None, "t1", "desc"),
        ("庆余年", None, None, "asc"),
        ("100%", None, None, "asc"),
        ("0_d", None, None, "asc"),
        ("ägypten", None, None, "asc"),
        ("nothing", None, None, "desc"),
    ):
        expected = await memory.list_tasks(limit=10, cursor=cursor, status=filter_status, order=order, q=q)
        actual = await persistent.list_tasks(limit=10, cursor=cursor, status=filter_status, order=order, q=q)
        assert actual == expected, (q, filter_status, cursor, order)
    assert [r.task_id for r in (await memory.list_tasks(limit=10, cursor=None, status=None, order="asc", q="DUNE"))[0]] == ["t0", "t1"]
    assert [r.task_id for r in (await memory.list_tasks(limit=10, cursor=None, status=None, order="asc", q="100%"))[0]] == ["t3"]
    for q in ("dune", "nothing", None):
        assert await persistent.count_tasks_by_status(q=q) == await memory.count_tasks_by_status(q=q)
    counts = await persistent.count_tasks_by_status(q="dune")
    assert (counts["success"], counts["failed"], sum(counts.values())) == (1, 1, 2)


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
