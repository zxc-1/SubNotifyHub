"""秒传任务存储的列表查询合同：排序（asc / desc）、多状态筛选、cursor 续页与全量状态计数。

内存与 SQLite 两种存储走同一组断言（与 test_persistent_store_contract.py 的 store fixture 同构）。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    MaterialMode,
    SourceStage,
    TaskStatus,
    TransferMode,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


def make_task_at(task_id: str, minute: int, *, status: TaskStatus = TaskStatus.PENDING) -> TransferTaskRecord:
    created = datetime(2026, 10, 1, tzinfo=UTC) + timedelta(minutes=minute)
    record = TransferTaskRecord(
        task_id=task_id,
        source_type="share_url",
        provider="115_share",
        source_identity=f"source:{task_id}",
        source_path="/a.mkv",
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.REJECT,
        material_mode=MaterialMode.REJECT,
        source_stage=SourceStage.NONE,
        status=status,
        created_at=created,
        updated_at=created,
    )
    return record


@pytest.fixture(params=["memory", "sqlite"])
def store(request: pytest.FixtureRequest, tmp_path):
    if request.param == "memory":
        return AsyncInMemoryNetdiskRapidStore()
    return PersistentNetdiskRapidStore(tmp_path / "runtime.db")


async def test_list_tasks_desc_pages_newest_first_with_cursor(store):
    # 插入顺序、task_id 顺序、created_at 顺序三者互不一致；ts 相同时按 task_id 倒序。
    await store.create_task(make_task_at("task-c", 5))
    await store.create_task(make_task_at("task-a", 10))
    await store.create_task(make_task_at("task-b", 1))
    await store.create_task(make_task_at("task-d", 10))

    page, cursor = await store.list_tasks(limit=2, cursor=None, status=None, order="desc")
    assert [item.task_id for item in page] == ["task-d", "task-a"]
    assert cursor == "task-a"

    page, cursor = await store.list_tasks(limit=2, cursor=cursor, status=None, order="desc")
    assert [item.task_id for item in page] == ["task-c", "task-b"]
    assert cursor is None

    ascending, _cursor = await store.list_tasks(limit=10, cursor=None, status=None, order="asc")
    assert [item.task_id for item in ascending] == ["task-b", "task-c", "task-a", "task-d"]


async def test_list_tasks_status_collection_matches_any_listed_status(store):
    await store.create_task(make_task_at("task-1", 1, status=TaskStatus.SUCCESS))
    await store.create_task(make_task_at("task-2", 2, status=TaskStatus.FAILED))
    await store.create_task(make_task_at("task-3", 3, status=TaskStatus.CLEANED))
    await store.create_task(make_task_at("task-4", 4, status=TaskStatus.SUCCESS))

    statuses = (TaskStatus.SUCCESS.value, TaskStatus.CLEANED.value)
    page, cursor = await store.list_tasks(limit=2, cursor=None, status=statuses, order="desc")
    assert [item.task_id for item in page] == ["task-4", "task-3"]
    assert cursor == "task-3"

    page, cursor = await store.list_tasks(limit=2, cursor=cursor, status=statuses, order="desc")
    assert [item.task_id for item in page] == ["task-1"]
    assert cursor is None


async def test_list_tasks_cursor_continues_after_cursor_task_leaves_status_filter(store):
    for minute, task_id in enumerate(("task-1", "task-2", "task-3"), start=1):
        await store.create_task(make_task_at(task_id, minute, status=TaskStatus.UPLOADING))

    page, cursor = await store.list_tasks(limit=1, cursor=None, status=TaskStatus.UPLOADING.value)
    assert [item.task_id for item in page] == ["task-1"]
    page, cursor = await store.list_tasks(limit=1, cursor=cursor, status=TaskStatus.UPLOADING.value)
    assert [item.task_id for item in page] == ["task-2"]

    # 翻页期间 cursor 指向的任务完成了、不再命中筛选：下一页仍应从它之后继续，而不是回到第一页。
    await store.update_task("task-2", TransferTaskPatch(status=TaskStatus.SUCCESS))
    page, cursor = await store.list_tasks(limit=1, cursor=cursor, status=TaskStatus.UPLOADING.value)
    assert [item.task_id for item in page] == ["task-3"]
    assert cursor is None


async def test_list_tasks_rejects_unknown_order(store):
    await store.create_task(make_task_at("task-1", 1))

    with pytest.raises(NetdiskRapidError) as exc:
        await store.list_tasks(limit=10, cursor=None, status=None, order="sideways")

    assert exc.value.code == "VALIDATION_ERROR"


async def test_count_tasks_by_status_covers_every_status_over_all_tasks(store):
    await store.create_task(make_task_at("task-1", 1, status=TaskStatus.SUCCESS))
    await store.create_task(make_task_at("task-2", 2, status=TaskStatus.FAILED))
    await store.create_task(make_task_at("task-3", 3, status=TaskStatus.UPLOADING))
    await store.update_task("task-3", TransferTaskPatch(status=TaskStatus.SUCCESS))

    counts = await store.count_tasks_by_status()

    assert set(counts) == {status.value for status in TaskStatus}
    assert counts["success"] == 2
    assert counts["failed"] == 1
    assert counts["uploading"] == 0
    assert sum(counts.values()) == 3


async def test_persistent_count_tasks_by_status_reads_persisted_rows(tmp_path):
    db_path = tmp_path / "runtime.db"
    writer = PersistentNetdiskRapidStore(db_path)
    await writer.create_task(make_task_at("task-1", 1, status=TaskStatus.CLEANED))
    await writer.create_task(make_task_at("task-2", 2, status=TaskStatus.CLEANED))

    counts = await PersistentNetdiskRapidStore(db_path).count_tasks_by_status()

    assert counts["cleaned"] == 2
    assert sum(counts.values()) == 2
