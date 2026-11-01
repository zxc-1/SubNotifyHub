from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from services.netdisk_rapid.batch_coordinator import BatchTransferCoordinator
from services.netdisk_rapid.execution import TransferUsecaseResult
from services.netdisk_rapid.models import (
    BatchExpansionStatus,
    BatchItemRecord,
    BatchStatus,
    BatchTaskPatch,
    BatchTaskRecord,
    MaterialMode,
    SourceStage,
    TaskStatus,
    TransferMode,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.task_runner import NetdiskRapidTaskRunner
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
from services.netdisk_rapid.worker import NetdiskRapidWorker

pytestmark = pytest.mark.asyncio


def batch_record(**changes):
    now = datetime.now(UTC)
    return replace(
        BatchTaskRecord("batch", BatchStatus.RUNNING, BatchExpansionStatus.COMPLETED, "115_normal", "0", "/dir", now, now, concurrency=2),
        **changes,
    )


def task_record(task_id, *, status=TaskStatus.PENDING):
    now = datetime.now(UTC)
    return TransferTaskRecord(
        task_id,
        "provider_share_entry",
        "123_share",
        task_id,
        f"/{task_id}",
        "115_normal",
        "0",
        TransferMode.REJECT,
        MaterialMode.REJECT,
        SourceStage.NATIVE,
        status,
        now,
        now,
        batch_id="batch",
        route_mode="native_only",
    )


def item_record(task_id, *, status=TaskStatus.PENDING, linked=True):
    now = datetime.now(UTC)
    return BatchItemRecord(
        "batch",
        task_id,
        "115_normal",
        "0",
        f"/{task_id}",
        status,
        now,
        now,
        task_id=task_id if linked else None,
        size=10,
        source_entry_ref=f"ref:{task_id}",
        source_entry_path=f"/{task_id}",
    )


@pytest.mark.parametrize("persistent", [False, True])
async def test_parallel_children_cannot_overwrite_final_batch_with_stale_running(tmp_path, persistent):
    allow_second, second_finished = asyncio.Event(), asyncio.Event()
    executing = ContextVar("batch_test_task", default="")
    base = PersistentNetdiskRapidStore if persistent else AsyncInMemoryNetdiskRapidStore

    class Store(base):
        async def update_batch(self, batch_id, patch):
            if executing.get() == "first" and patch.status is BatchStatus.RUNNING:
                allow_second.set()
                await second_finished.wait()
            return await super().update_batch(batch_id, patch)

    first_store = Store(tmp_path / "runtime.db") if persistent else Store()
    second_store = Store(tmp_path / "runtime.db") if persistent else first_store
    await first_store.create_batch(batch_record())
    for task_id in ("first", "second"):
        await first_store.create_task(task_record(task_id))
        await first_store.upsert_batch_item(item_record(task_id))

    class Ingest:
        async def execute(self, record, **_kwargs):
            if record.task_id == "second":
                await allow_second.wait()
            return TransferUsecaseResult(True, TransferMode.TARGET_HASH_RAPID)

    runners = {task_id: NetdiskRapidTaskRunner(store=store, ingest_executor=Ingest()) for task_id, store in (("first", first_store), ("second", second_store))}

    class Usecase:
        async def run_task(self, task_id, context):
            token = executing.set(task_id)
            try:
                await runners[task_id].run_task(task_id, context)
            finally:
                executing.reset(token)
                (allow_second if task_id == "first" else second_finished).set()

    worker = NetdiskRapidWorker(usecase=Usecase(), store=first_store)
    try:
        await worker.enqueue_task("first")
        await worker.enqueue_task("second")
        await asyncio.wait_for(worker.join(), timeout=3)
        assert worker.last_errors == {}
        assert [item.status for item in await first_store.list_batch_items("batch")] == [TaskStatus.SUCCESS, TaskStatus.SUCCESS]
        batch = await first_store.get_batch("batch")
        assert batch.status is BatchStatus.SUCCESS
        assert batch.success_count == 2 and batch.processed_bytes == 20
    finally:
        allow_second.set()
        second_finished.set()
        await worker.drain_or_cancel(timeout=1)


@pytest.mark.parametrize("persistent", [False, True])
@pytest.mark.parametrize("caller", ["runner", "coordinator"])
@pytest.mark.parametrize(
    "status, expansion, children, expected",
    [
        (BatchStatus.RUNNING, BatchExpansionStatus.RUNNING, [TaskStatus.SUCCESS], BatchStatus.RUNNING),
        (BatchStatus.PENDING, BatchExpansionStatus.PENDING, [], BatchStatus.PENDING),
        (BatchStatus.CANCEL_REQUESTED, BatchExpansionStatus.COMPLETED, [TaskStatus.UPLOADING], BatchStatus.CANCEL_REQUESTED),
        (BatchStatus.CANCELLED, BatchExpansionStatus.COMPLETED, [TaskStatus.SUCCESS], BatchStatus.CANCELLED),
        (BatchStatus.FAILED, BatchExpansionStatus.FAILED, [TaskStatus.SUCCESS], BatchStatus.FAILED),
        (BatchStatus.RUNNING, BatchExpansionStatus.COMPLETED, [TaskStatus.MOVING], BatchStatus.RUNNING),
        (BatchStatus.RUNNING, BatchExpansionStatus.COMPLETED, [TaskStatus.AWAITING_CONFIRMATION], BatchStatus.RUNNING),
        (BatchStatus.RUNNING, BatchExpansionStatus.COMPLETED, [TaskStatus.SKIPPED], BatchStatus.PARTIAL_SUCCESS),
        (BatchStatus.RUNNING, BatchExpansionStatus.COMPLETED, [TaskStatus.SUCCESS, TaskStatus.SKIPPED], BatchStatus.PARTIAL_SUCCESS),
        (BatchStatus.RUNNING, BatchExpansionStatus.COMPLETED, [TaskStatus.FAILED], BatchStatus.FAILED),
        (BatchStatus.RUNNING, BatchExpansionStatus.COMPLETED, [TaskStatus.CANCELLED], BatchStatus.CANCELLED),
    ],
)
async def test_shared_summary_preserves_expansion_cancellation_and_nonterminal_states(tmp_path, persistent, caller, status, expansion, children, expected):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    await store.create_batch(batch_record(status=status, expansion_status=expansion))
    for index, child_status in enumerate(children):
        await store.upsert_batch_item(item_record(str(index), status=child_status, linked=False))
    if caller == "runner":
        await NetdiskRapidTaskRunner(store=store, ingest_executor=None)._recompute_batch_status("batch")
    else:
        await BatchTransferCoordinator(store=store, task_service=None).recompute_batch_status("batch")
    assert (await store.get_batch("batch")).status is expected


@pytest.mark.parametrize("persistent", [False, True])
async def test_initial_item_registration_keeps_already_completed_task_status(tmp_path, persistent):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    await store.create_batch(batch_record())
    await store.create_task(task_record("finished", status=TaskStatus.SUCCESS))
    registered = await store.upsert_batch_item(item_record("finished"))
    assert registered.status is TaskStatus.SUCCESS
    assert registered.source_entry_ref == "ref:finished"
    assert registered.source_entry_path == "/finished"
    summary = await store.get_batch("batch")
    assert summary.status is BatchStatus.SUCCESS and summary.success_count == 1


@pytest.mark.parametrize("persistent", [False, True])
async def test_sync_child_preserves_native_locator_fields(tmp_path, persistent):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    await store.create_batch(batch_record())
    await store.create_task(task_record("child"))
    await store.upsert_batch_item(item_record("child"))

    class Ingest:
        async def execute(self, _record, **_kwargs):
            return TransferUsecaseResult(True, TransferMode.TARGET_HASH_RAPID)

    await NetdiskRapidTaskRunner(store=store, ingest_executor=Ingest()).run_task("child", SimpleNamespace(cancel_requested=lambda: False))
    (item,) = await store.list_batch_items("batch")
    assert item.source_entry_ref == "ref:child" and item.source_entry_path == "/child"


@pytest.mark.parametrize("persistent", [False, True])
async def test_batch_waits_until_all_known_targets_are_registered(tmp_path, persistent):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    await store.create_batch(batch_record(total_count=2))
    await store.upsert_batch_item(item_record("first", status=TaskStatus.SUCCESS, linked=False))

    await BatchTransferCoordinator(store=store, task_service=None).recompute_batch_status("batch")

    assert (await store.get_batch("batch")).status is BatchStatus.RUNNING


@pytest.mark.parametrize("persistent", [False, True])
async def test_delayed_child_sync_uses_current_task_state(tmp_path, persistent):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    await store.create_batch(batch_record())
    original = await store.create_task(task_record("child"))
    await store.upsert_batch_item(item_record("child"))
    await store.update_task("child", TransferTaskPatch(status=TaskStatus.SUCCESS))

    await NetdiskRapidTaskRunner(store=store, ingest_executor=None)._sync_batch_child(original)

    assert (await store.list_batch_items("batch"))[0].status is TaskStatus.SUCCESS
    assert (await store.get_batch("batch")).status is BatchStatus.SUCCESS


@pytest.mark.parametrize("persistent", [False, True])
async def test_native_multi_target_submission_keeps_already_finished_batch(tmp_path, persistent):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()

    class Ingest:
        async def execute(self, _record, **_kwargs):
            return TransferUsecaseResult(True, TransferMode.TARGET_HASH_RAPID)

    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=Ingest())

    class ImmediateWorker:
        async def enqueue_task(self, task_id):
            await runner.run_task(task_id, SimpleNamespace(cancel_requested=lambda: False))

    service = NetdiskRapidTaskService(store=store, worker=ImmediateWorker())
    receipt = await service.submit_multi_target(
        source_type="provider_share_entry",
        provider="123_share",
        source_identity="synthetic-source",
        source_path="/file",
        source_share_id="synthetic-share",
        source_entry_ref="ref:file",
        source_entry_path="/file",
        targets=[("115_normal", "1"), ("115_normal", "2")],
    )

    children, _ = await store.list_tasks(limit=10, cursor=None, status=None)
    assert len(children) == 2 and all(task.status is TaskStatus.SUCCESS for task in children)
    items = await store.list_batch_items(receipt.batch_id)
    assert len(items) == 2 and all(item.status is TaskStatus.SUCCESS for item in items)
    batch = await store.get_batch(receipt.batch_id)
    assert batch.status is BatchStatus.SUCCESS and batch.success_count == 2


@pytest.mark.parametrize("persistent", [False, True])
@pytest.mark.parametrize("children", [[], [TaskStatus.CANCELLED], [TaskStatus.SUCCESS, TaskStatus.CANCELLED]])
async def test_cancel_requested_batch_finishes_cancelled_when_children_settle(tmp_path, persistent, children):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    await store.create_batch(batch_record())
    for index, status in enumerate(children):
        await store.upsert_batch_item(item_record(str(index), status=status, linked=False))
    await store.update_batch("batch", BatchTaskPatch(status=BatchStatus.CANCEL_REQUESTED))

    result = await store.recompute_batch_status("batch")

    assert result.status is BatchStatus.CANCELLED


@pytest.mark.parametrize("persistent", [False, True])
async def test_old_run_sync_cannot_restore_failed_item_after_retry(tmp_path, persistent):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    await store.create_batch(batch_record())
    previous = await store.create_task(task_record("retry", status=TaskStatus.FAILED))
    await store.upsert_batch_item(item_record("retry", status=TaskStatus.FAILED))
    await store.reset_retryable_batch_children("batch")
    await store.update_task("retry", TransferTaskPatch(status=TaskStatus.PENDING, increment_run_no=True))
    await store.update_batch("batch", BatchTaskPatch(status=BatchStatus.RUNNING, increment_run_no=True))

    await NetdiskRapidTaskRunner(store=store, ingest_executor=None)._sync_batch_child(previous)

    assert (await store.list_batch_items("batch"))[0].status is TaskStatus.PENDING
    batch = await store.get_batch("batch")
    assert batch.status is BatchStatus.RUNNING and batch.failed_count == 0


@pytest.mark.parametrize("persistent", [False, True])
async def test_native_batch_retry_keeps_synchronously_completed_children(tmp_path, persistent):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    await store.create_batch(batch_record(source_type="provider_share_directory", provider="123_share", status=BatchStatus.FAILED, total_count=1))
    await store.create_task(task_record("retry", status=TaskStatus.FAILED))
    await store.upsert_batch_item(item_record("retry", status=TaskStatus.FAILED))

    class Ingest:
        async def execute(self, _record, **_kwargs):
            return TransferUsecaseResult(True, TransferMode.TARGET_HASH_RAPID)

    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=Ingest())

    class ImmediateWorker:
        async def enqueue_task(self, task_id):
            await runner.run_task(task_id, SimpleNamespace(cancel_requested=lambda: False))

    result = await NetdiskRapidTaskService(store=store, worker=ImmediateWorker()).retry_batch("batch")

    assert (await store.get_task("retry")).status is TaskStatus.SUCCESS
    batch = await store.get_batch("batch")
    assert batch.status is BatchStatus.SUCCESS and batch.success_count == 1 and batch.run_no == 2
    assert result.status == "success"


@pytest.mark.parametrize("persistent", [False, True])
@pytest.mark.parametrize("child_count", [1, 2])
async def test_retry_initialization_cannot_inherit_old_child_cancellation(tmp_path, monkeypatch, persistent, child_count):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    await store.create_batch(batch_record(source_type="provider_share_directory", provider="123_share", total_count=child_count))
    previous = []
    for index in range(child_count):
        task_id = f"retry-{index}"
        previous.append(await store.create_task(task_record(task_id, status=TaskStatus.CANCELLED)))
        await store.upsert_batch_item(item_record(task_id, status=TaskStatus.CANCELLED))

    class Ingest:
        async def execute(self, _record, **_kwargs):
            return TransferUsecaseResult(True, TransferMode.TARGET_HASH_RAPID)

    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=Ingest())
    original_update = store.update_task

    async def delayed_retry_update(task_id, patch):
        if patch.status is TaskStatus.PENDING and patch.increment_run_no:
            # A previous runner may finish its batch sync while retry prepares
            # another child's new run, before that child's write can complete.
            for record in previous:
                await runner._sync_batch_child(record)
        return await original_update(task_id, patch)

    monkeypatch.setattr(store, "update_task", delayed_retry_update)

    class ImmediateWorker:
        async def enqueue_task(self, task_id):
            await runner.run_task(task_id, SimpleNamespace(cancel_requested=lambda: False))

    result = await NetdiskRapidTaskService(store=store, worker=ImmediateWorker()).retry_batch("batch")

    tasks, _ = await store.list_tasks(limit=10, cursor=None, status=None)
    assert all(task.status is TaskStatus.SUCCESS and task.run_no == 2 for task in tasks)
    current = await store.get_batch("batch")
    assert current.status is BatchStatus.SUCCESS and current.run_no == 2 and current.success_count == child_count
    assert result.status == "success"


@pytest.mark.parametrize("persistent", [False, True])
async def test_retry_preserves_user_cancellation_after_new_batch_is_published(tmp_path, monkeypatch, persistent):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    await store.create_batch(batch_record(source_type="provider_share_directory", provider="123_share", total_count=1))
    await store.create_task(task_record("retry", status=TaskStatus.FAILED))
    await store.upsert_batch_item(item_record("retry", status=TaskStatus.FAILED))
    executed = []
    cancelled = set()

    class Ingest:
        async def execute(self, record, **_kwargs):
            executed.append(record.task_id)
            return TransferUsecaseResult(True, TransferMode.TARGET_HASH_RAPID)

    runner = NetdiskRapidTaskRunner(store=store, ingest_executor=Ingest())

    class Worker:
        def request_cancel(self, task_id):
            cancelled.add(task_id)

        async def enqueue_task(self, task_id):
            await runner.run_task(task_id, SimpleNamespace(cancel_requested=lambda: task_id in cancelled))

    service = NetdiskRapidTaskService(store=store, worker=Worker())
    original_update = store.update_batch

    async def cancel_published_run(batch_id, patch):
        updated = await original_update(batch_id, patch)
        if patch.increment_run_no:
            await service.cancel_batch(batch_id)
        return updated

    monkeypatch.setattr(store, "update_batch", cancel_published_run)

    result = await service.retry_batch("batch")

    assert executed == []
    assert (await store.get_task("retry")).status is TaskStatus.CANCELLED
    assert (await store.get_batch("batch")).status is BatchStatus.CANCELLED
    assert result.status == "cancelled"


async def test_persistent_child_and_summary_writes_roll_back_together(tmp_path):
    import sqlite3

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    await store.create_batch(batch_record())
    await store.create_task(task_record("child"))
    await store.upsert_batch_item(item_record("child"))
    completed = await store.update_task("child", TransferTaskPatch(status=TaskStatus.SUCCESS))
    async with store._connection() as conn:
        await conn.execute(
            "CREATE TRIGGER reject_batch_summary BEFORE INSERT ON netdisk_rapid_kv "
            "WHEN NEW.kind = 'batch' BEGIN SELECT RAISE(FAIL, 'synthetic batch commit failure'); END"
        )
        await conn.commit()

    with pytest.raises(sqlite3.IntegrityError, match="synthetic batch commit failure"):
        await store.sync_batch_child(completed)

    reopened = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    assert (await reopened.list_batch_items("batch"))[0].status is TaskStatus.PENDING
    batch = await reopened.get_batch("batch")
    assert batch.status is BatchStatus.RUNNING and batch.success_count == 0
    async with store._connection() as conn:
        await conn.execute("DROP TRIGGER reject_batch_summary")
        await conn.commit()
    await reopened.sync_batch_child(completed)
    assert (await reopened.get_batch("batch")).status is BatchStatus.SUCCESS
