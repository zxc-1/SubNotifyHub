from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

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
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
from services.netdisk_rapid.worker import NetdiskRapidWorker

pytestmark = pytest.mark.asyncio


class FakeUsecase:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def run_task(self, task_id: str, context):
        self.calls.append(task_id)
        assert context.task_id == task_id


async def test_worker_processes_queue_and_stops_accepting():
    usecase = FakeUsecase()
    worker = NetdiskRapidWorker(usecase=usecase)

    await worker.start()
    await worker.enqueue_task("task-1")
    await asyncio.wait_for(worker.join(), timeout=1)
    await worker.stop_accepting()
    await worker.drain_or_cancel()

    assert usecase.calls == ["task-1"]
    assert worker.accepting is False


async def test_worker_cancel_token_is_visible_to_context():
    seen = []

    class Usecase:
        async def run_task(self, task_id: str, context):
            seen.append(context.cancel_requested())

    worker = NetdiskRapidWorker(usecase=Usecase())
    worker.request_cancel("task-1")
    await worker.start()
    await worker.enqueue_task("task-1")
    await asyncio.wait_for(worker.join(), timeout=1)
    await worker.drain_or_cancel()

    assert seen == [True]


async def test_worker_clear_cancel_removes_stale_retry_token():
    seen = []

    class Usecase:
        async def run_task(self, task_id: str, context):
            seen.append(context.cancel_requested())

    worker = NetdiskRapidWorker(usecase=Usecase())
    worker.request_cancel("task-1")
    worker.clear_cancel("task-1")
    await worker.start()
    await worker.enqueue_task("task-1")
    await asyncio.wait_for(worker.join(), timeout=1)
    await worker.drain_or_cancel()

    assert seen == [False]


async def test_worker_continues_after_unhandled_task_exception():
    seen = []

    class TransportFailure(Exception):
        pass

    class Usecase:
        async def run_task(self, task_id: str, context):
            del context
            if task_id == "task-1":
                raise TransportFailure("temporary transport failure")
            seen.append(task_id)

    worker = NetdiskRapidWorker(usecase=Usecase())
    await worker.start()
    await worker.enqueue_task("task-1")
    await worker.enqueue_task("task-2")
    await asyncio.wait_for(worker.join(), timeout=1)
    await worker.drain_or_cancel()

    assert seen == ["task-2"]
    assert "task-1" in worker.last_errors


async def test_worker_clears_cancel_token_after_task_completes():
    # request_cancel 后任务仍正常跑完时，完成收尾应清理取消标记，避免 _cancel_requested 无限增长。
    class Usecase:
        async def run_task(self, task_id: str, context):
            del context

    worker = NetdiskRapidWorker(usecase=Usecase())
    worker.request_cancel("task-1")
    await worker.start()
    await worker.enqueue_task("task-1")
    await asyncio.wait_for(worker.join(), timeout=1)
    await worker.drain_or_cancel()

    assert worker.is_cancel_requested("task-1") is False


class BlockingUsecase:
    def __init__(self):
        self.started = asyncio.Queue()
        self.release = asyncio.Event()
        self.active = set()
        self.calls = []
        self.maximum = 0

    async def run_task(self, task_id, context):
        assert context.task_id == task_id
        assert task_id not in self.active
        self.calls.append(task_id)
        self.active.add(task_id)
        self.maximum = max(self.maximum, len(self.active))
        self.started.put_nowait(task_id)
        try:
            await self.release.wait()
        finally:
            self.active.remove(task_id)


async def test_worker_runs_two_tasks_concurrently_by_default_and_deduplicates_active_ids():
    usecase = BlockingUsecase()
    worker = NetdiskRapidWorker(usecase=usecase)
    try:
        for task_id in ("one", "one", "two", "three"):
            await worker.enqueue_task(task_id)
        first = await asyncio.wait_for(usecase.started.get(), timeout=1)
        second = await asyncio.wait_for(usecase.started.get(), timeout=1)
        assert {first, second} == {"one", "two"}
        await worker.enqueue_task("one")
        assert usecase.started.empty()
        usecase.release.set()
        await asyncio.wait_for(worker.join(), timeout=1)
        assert usecase.calls == ["one", "two", "three"]
        assert usecase.maximum == 2
    finally:
        usecase.release.set()
        await worker.drain_or_cancel(timeout=1)


async def test_worker_enforces_batch_quota_without_blocking_other_batches():
    store = AsyncInMemoryNetdiskRapidStore()
    now = datetime.now(UTC)
    for batch_id in ("batch-a", "batch-b"):
        await store.create_batch(
            BatchTaskRecord(batch_id, BatchStatus.PENDING, BatchExpansionStatus.COMPLETED, "115_normal", "0", "/", now, now, concurrency=1)
        )
    for task_id, batch_id in (("a1", "batch-a"), ("a2", "batch-a"), ("b1", "batch-b")):
        await store.create_task(
            TransferTaskRecord(
                task_id,
                "share_url",
                "123_share",
                task_id,
                "/",
                "115_normal",
                "0",
                TransferMode.REJECT,
                MaterialMode.REJECT,
                SourceStage.NATIVE,
                TaskStatus.PENDING,
                now,
                now,
                batch_id=batch_id,
            )
        )
    usecase = BlockingUsecase()
    worker = NetdiskRapidWorker(usecase=usecase, store=store, max_concurrency=2)
    try:
        for task_id in ("a1", "a2", "b1"):
            await worker.enqueue_task(task_id)
        first = await asyncio.wait_for(usecase.started.get(), timeout=1)
        second = await asyncio.wait_for(usecase.started.get(), timeout=1)
        assert {first, second} == {"a1", "b1"}
        assert usecase.started.empty()
        usecase.release.set()
        await asyncio.wait_for(worker.join(), timeout=1)
        assert sorted(usecase.calls) == ["a1", "a2", "b1"]
    finally:
        usecase.release.set()
        await worker.drain_or_cancel(timeout=1)


async def test_queue_backpressure_unblocks_with_rejection_when_stopping():
    usecase = BlockingUsecase()
    worker = NetdiskRapidWorker(usecase=usecase, max_concurrency=1, queue_maxsize=1)
    blocked = None
    try:
        await worker.enqueue_task("active")
        assert await asyncio.wait_for(usecase.started.get(), timeout=1) == "active"
        await worker.enqueue_task("queued")
        blocked = asyncio.create_task(worker.enqueue_task("overflow"))
        await asyncio.sleep(0)
        assert not blocked.done()
        await worker.stop_accepting()
        with pytest.raises(RuntimeError, match="not accepting"):
            await asyncio.wait_for(blocked, timeout=1)
        usecase.release.set()
        await asyncio.wait_for(worker.join(), timeout=1)
        assert usecase.calls == ["active", "queued"]
    finally:
        if blocked is not None:
            blocked.cancel()
            await asyncio.gather(blocked, return_exceptions=True)
        usecase.release.set()
        await worker.drain_or_cancel(timeout=1)


async def test_shutdown_timeout_releases_pending_and_running_jobs_for_restart():
    usecase = BlockingUsecase()
    worker = NetdiskRapidWorker(usecase=usecase, max_concurrency=1)
    try:
        await worker.enqueue_task("active")
        assert await asyncio.wait_for(usecase.started.get(), timeout=1) == "active"
        await worker.enqueue_task("queued")
        await worker.drain_or_cancel(timeout=0.01)
        await asyncio.wait_for(worker.join(), timeout=1)
        assert not usecase.active
        assert usecase.calls == ["active"]
        usecase.release.set()
        await worker.start()
        await worker.enqueue_task("active")
        await worker.enqueue_task("queued")
        await asyncio.wait_for(worker.join(), timeout=1)
        assert usecase.calls == ["active", "active", "queued"]
    finally:
        usecase.release.set()
        await worker.drain_or_cancel(timeout=1)


async def test_retry_new_run_waits_for_previous_cleanup_without_being_deduplicated():
    from services.netdisk_rapid.errors import NetdiskRapidError
    from services.netdisk_rapid.execution import TransferUsecaseResult
    from services.netdisk_rapid.task_runner import NetdiskRapidTaskRunner
    from services.netdisk_rapid.task_service import NetdiskRapidTaskService

    cleanup_started = asyncio.Event()
    release_cleanup = asyncio.Event()
    calls = []

    class Ingest:
        async def execute(self, record, **_kwargs):
            calls.append(record.run_no)
            if record.run_no == 1:
                raise NetdiskRapidError("SYNTHETIC_FAILURE", "synthetic failure")
            return TransferUsecaseResult(success=True, transfer_mode=TransferMode.TARGET_HASH_RAPID)

        async def release_task(self, _record):
            cleanup_started.set()
            await release_cleanup.wait()

    now = datetime.now(UTC)
    store = AsyncInMemoryNetdiskRapidStore()
    await store.create_task(
        TransferTaskRecord(
            "retry",
            "provider_share_entry",
            "123_share",
            "synthetic",
            "/entry",
            "115_normal",
            "0",
            TransferMode.REJECT,
            MaterialMode.REJECT,
            SourceStage.NATIVE,
            TaskStatus.PENDING,
            now,
            now,
            route_mode="native_only",
        )
    )
    worker = NetdiskRapidWorker(usecase=NetdiskRapidTaskRunner(store=store, ingest_executor=Ingest()))
    service = NetdiskRapidTaskService(store=store, worker=worker)
    service.native_only = True
    try:
        await worker.enqueue_task("retry")
        await asyncio.wait_for(cleanup_started.wait(), timeout=1)
        await service.retry_task("retry")
        assert calls == [1]
        release_cleanup.set()
        await asyncio.wait_for(worker.join(), timeout=1)
        assert calls == [1, 2]
        assert (await store.get_task("retry")).status is TaskStatus.SUCCESS
    finally:
        release_cleanup.set()
        await worker.drain_or_cancel(timeout=1)


async def test_old_run_cleanup_preserves_cancel_marker_for_queued_new_run():
    from services.netdisk_rapid.models import TransferTaskPatch

    started = asyncio.Event()
    finish = asyncio.Event()
    cancelled = []
    store = AsyncInMemoryNetdiskRapidStore()
    now = datetime.now(UTC)
    await store.create_task(
        TransferTaskRecord(
            "task",
            "share_url",
            "123_share",
            "synthetic",
            "/",
            "115_normal",
            "0",
            TransferMode.REJECT,
            MaterialMode.REJECT,
            SourceStage.NATIVE,
            TaskStatus.PENDING,
            now,
            now,
        )
    )

    class Usecase:
        async def run_task(self, task_id, context):
            run_no = (await store.get_task(task_id)).run_no
            if run_no == 1:
                started.set()
                await finish.wait()
            else:
                cancelled.append(context.cancel_requested())

    worker = NetdiskRapidWorker(usecase=Usecase(), store=store)
    try:
        await worker.enqueue_task("task")
        await asyncio.wait_for(started.wait(), timeout=1)
        await store.update_task("task", TransferTaskPatch(increment_run_no=True))
        await worker.enqueue_task("task")
        worker.request_cancel("task")
        finish.set()
        await asyncio.wait_for(worker.join(), timeout=1)
        assert cancelled == [True]
        assert not worker.is_cancel_requested("task")
    finally:
        finish.set()
        await worker.drain_or_cancel(timeout=1)
