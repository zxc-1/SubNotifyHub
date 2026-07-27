from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.execution import TransferUsecaseResult
from services.netdisk_rapid.managed_source_cleaner import ManagedSourceCleaner
from services.netdisk_rapid.models import (
    BatchExpansionStatus,
    BatchItemRecord,
    BatchStatus,
    BatchTaskPatch,
    SourceDisposition,
    TaskStatus,
    TemporaryResourceRecord,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskPatch,
)
from services.netdisk_rapid.options import RapidBatchOptions
from services.netdisk_rapid.task_runner import NetdiskRapidTaskRunner
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
from services.netdisk_rapid.worker import NetdiskRapidWorker

pytestmark = pytest.mark.asyncio


class RecordingWorker:
    def __init__(self) -> None:
        self.enqueued: list[str] = []
        self.cleared: list[str] = []
        self.fail = False
        self.fail_on: int | None = None
        self.retry_calls = 0

    async def enqueue_task(self, task_id: str) -> None:
        if self.fail:
            raise RuntimeError("task enqueue failed")
        if self.fail_on is not None:
            self.retry_calls += 1
            if self.retry_calls == self.fail_on:
                raise RuntimeError("child enqueue failed")
        self.enqueued.append(task_id)

    def clear_cancel(self, task_id: str) -> None:
        self.cleared.append(task_id)


class RecordingBatchWorker:
    def __init__(self) -> None:
        self.enqueued: list[str] = []
        self.fail = False

    async def enqueue_batch(self, batch_id: str) -> None:
        if self.fail:
            raise RuntimeError("batch enqueue failed")
        self.enqueued.append(batch_id)


class CountingWorker(NetdiskRapidWorker):
    def __init__(self, *, usecase) -> None:
        super().__init__(usecase=usecase)
        self.enqueue_count = 0

    async def enqueue_task(self, task_id: str) -> None:
        self.enqueue_count += 1
        await super().enqueue_task(task_id)


class FailSecondEnqueueWorker(CountingWorker):
    async def enqueue_task(self, task_id: str) -> None:
        if self.enqueue_count == 1:
            self.enqueue_count += 1
            raise RuntimeError("task enqueue failed")
        await super().enqueue_task(task_id)


class RetryOrderStore(AsyncInMemoryNetdiskRapidStore):
    def __init__(self, retry_phase: str) -> None:
        super().__init__()
        self.retry_phase = retry_phase
        self.worker: CountingWorker | None = None
        self.baseline_enqueue_count = 0
        self.runner_started = asyncio.Event()
        self.armed = False

    async def append_attempt(self, task_id: str, attempt: TransferAttemptRecord) -> TransferAttemptRecord:
        if self.armed and attempt.phase == self.retry_phase and self.worker is not None and self.worker.enqueue_count > self.baseline_enqueue_count:
            await self.runner_started.wait()
        return await super().append_attempt(task_id, attempt)


class AttemptObservingRunner:
    def __init__(self, store: RetryOrderStore) -> None:
        self.store = store
        self.calls: dict[str, int] = {}
        self.retry_cancel_values: list[bool] = []

    async def run_task(self, task_id: str, context) -> None:
        call_no = self.calls.get(task_id, 0) + 1
        self.calls[task_id] = call_no
        if call_no == 1:
            return
        self.retry_cancel_values.append(context.cancel_requested())
        self.store.runner_started.set()
        record = await self.store.get_task(task_id)
        await self.store.append_attempt(
            task_id,
            TransferAttemptRecord(TransferMode.REJECT, phase="worker_run", run_no=record.run_no),
        )


class RetryOwnerWindowStore(AsyncInMemoryNetdiskRapidStore):
    def __init__(self) -> None:
        super().__init__()
        self.retry_owner_id: str | None = None
        self.release_blocker: asyncio.Event | None = None
        self.stale_item_done: asyncio.Event | None = None

    async def acquire_temp_resource(
        self,
        resource_id: str,
        owner_id: str,
        lease_expires_at: datetime,
        expected_lifecycle_version: int,
    ):
        owner = await super().acquire_temp_resource(resource_id, owner_id, lease_expires_at, expected_lifecycle_version)
        if owner_id == self.retry_owner_id and self.release_blocker is not None and self.stale_item_done is not None:
            self.release_blocker.set()
            await asyncio.wait_for(self.stale_item_done.wait(), timeout=1)
        return owner


class FailingTaskRegistrationStore(AsyncInMemoryNetdiskRapidStore):
    def __init__(self, failure_stage: str) -> None:
        super().__init__()
        self.failure_stage = failure_stage

    async def acquire_temp_resource(
        self,
        resource_id: str,
        owner_id: str,
        lease_expires_at: datetime,
        expected_lifecycle_version: int,
    ):
        owner = await super().acquire_temp_resource(
            resource_id,
            owner_id,
            lease_expires_at,
            expected_lifecycle_version,
        )
        if self.failure_stage == "acquire":
            raise RuntimeError("task acquire failed")
        return owner

    async def create_task(self, record):
        created = await super().create_task(record)
        if self.failure_stage == "create":
            raise RuntimeError("task create failed")
        return created

    async def append_attempt(self, task_id: str, attempt: TransferAttemptRecord) -> TransferAttemptRecord:
        stored = await super().append_attempt(task_id, attempt)
        if self.failure_stage == "attempt":
            raise RuntimeError("task attempt failed")
        return stored


class FailingTaskCompensationStore(AsyncInMemoryNetdiskRapidStore):
    def __init__(self, failure_stage: str) -> None:
        super().__init__()
        self.failure_stage = failure_stage

    async def get_task(self, task_id: str):
        if self.failure_stage == "get":
            raise RuntimeError("compensation get failed")
        return await super().get_task(task_id)

    async def update_task(self, task_id: str, patch: TransferTaskPatch):
        if self.failure_stage == "update":
            raise RuntimeError("compensation update failed")
        return await super().update_task(task_id, patch)

    async def release_temp_resource_owner(
        self,
        resource_id: str,
        owner_id: str,
        expected_lifecycle_version: int,
    ):
        released = await super().release_temp_resource_owner(resource_id, owner_id, expected_lifecycle_version)
        if self.failure_stage == "release":
            raise RuntimeError("compensation release failed")
        return released


class RaisingWorker:
    def __init__(self, error: BaseException) -> None:
        self.error = error

    async def enqueue_task(self, task_id: str) -> None:
        raise self.error


class BlockingRetryExecutor:
    def __init__(self, store: AsyncInMemoryNetdiskRapidStore) -> None:
        self.store = store
        self.blocker_started = asyncio.Event()
        self.release_blocker = asyncio.Event()
        self.retry_started = asyncio.Event()
        self.release_retry = asyncio.Event()
        self.released_task_ids: list[str] = []

    async def execute(self, record, *, progress_sink, cancel_requested) -> TransferUsecaseResult:
        if record.source_path == "/blocker.mkv":
            self.blocker_started.set()
            await self.release_blocker.wait()
        else:
            self.retry_started.set()
            await self.release_retry.wait()
        return TransferUsecaseResult(True, TransferMode.REJECT)

    async def release_task(self, record) -> None:
        self.released_task_ids.append(record.task_id)
        if record.source_temp_resource_id is not None:
            await self.store.release_temp_resource_owner(
                record.source_temp_resource_id,
                record.task_id,
                record.source_temp_resource_version or 0,
            )


class ObservingTaskRunner:
    def __init__(self, runner: NetdiskRapidTaskRunner, store: AsyncInMemoryNetdiskRapidStore) -> None:
        self.runner = runner
        self.store = store
        self.target_task_id: str | None = None
        self.target_observations: list[tuple[TaskStatus, bool]] = []
        self.stale_item_done = asyncio.Event()

    async def run_task(self, task_id: str, context) -> None:
        is_target = task_id == self.target_task_id
        if is_target:
            record = await self.store.get_task(task_id)
            self.target_observations.append((record.status, context.cancel_requested()))
        await self.runner.run_task(task_id, context)
        if is_target and len(self.target_observations) == 1:
            self.stale_item_done.set()


async def retry_race_runtime():
    store = RetryOwnerWindowStore()
    executor = BlockingRetryExecutor(store)
    runner = ObservingTaskRunner(NetdiskRapidTaskRunner(store=store, ingest_executor=executor), store)
    worker = NetdiskRapidWorker(usecase=runner)
    service = NetdiskRapidTaskService(store=store, worker=worker, batch_worker=RecordingBatchWorker())
    await service.submit_openlist_path(path="/blocker.mkv", target_cid="0", target_type="115_normal")
    await asyncio.wait_for(executor.blocker_started.wait(), timeout=1)
    return store, executor, runner, worker, service


async def managed_resource(store: AsyncInMemoryNetdiskRapidStore, suffix: str) -> TemporaryResourceRecord:
    now = datetime.now(UTC)
    resource = TemporaryResourceRecord(
        f"openlist-dynamic:quark_share:{suffix}",
        "openlist_storage",
        "quark_share",
        "/mount",
        "17",
        f"quark_share:{suffix}",
        now + timedelta(hours=1),
        "pending",
    )
    return await store.upsert_temp_resource(resource)


async def managed_task(
    service: NetdiskRapidTaskService,
    store: AsyncInMemoryNetdiskRapidStore,
    suffix: str,
    *,
    password: str | None = None,
):
    resource = await managed_resource(store, suffix)
    receipt = await service.submit_managed_openlist_path(
        path="/mount/a.mkv",
        target_cid="0",
        target_type="115_normal",
        source_temp_resource_id=resource.resource_id,
        source_temp_resource_version=resource.lifecycle_version,
        provider="quark_share",
        source_password=password,
    )
    return resource, receipt


async def managed_batch(
    service: NetdiskRapidTaskService,
    store: AsyncInMemoryNetdiskRapidStore,
    suffix: str,
):
    resource = await managed_resource(store, suffix)
    receipt = await service.submit_managed_openlist_directory(
        path="/mount/Season",
        target_cid="0",
        target_type="115_normal",
        options=RapidBatchOptions(),
        provider="quark_share",
        source_temp_resource_id=resource.resource_id,
        source_temp_resource_version=resource.lifecycle_version,
    )
    return resource, receipt


@pytest.mark.parametrize("failure_stage", ["acquire", "create", "attempt", "enqueue"])
async def test_managed_task_registration_failure_releases_owner_and_does_not_block_ttl_cleanup(
    failure_stage: str,
) -> None:
    store = FailingTaskRegistrationStore(failure_stage)
    worker = RecordingWorker()
    worker.fail = failure_stage == "enqueue"
    service = NetdiskRapidTaskService(store=store, worker=worker)
    resource = await managed_resource(store, f"registration-{failure_stage}")

    with pytest.raises(RuntimeError, match=f"task {failure_stage} failed"):
        await service.submit_managed_openlist_path(
            path="/mount/a.mkv",
            target_cid="0",
            target_type="115_normal",
            source_temp_resource_id=resource.resource_id,
            source_temp_resource_version=resource.lifecycle_version,
            provider="quark_share",
        )

    tasks, _cursor = await store.list_tasks(limit=10, cursor=None, status=None)
    if failure_stage == "acquire":
        assert tasks == ()
    else:
        assert len(tasks) == 1
        assert tasks[0].status is TaskStatus.FAILED
        assert tasks[0].error_code == "TASK_SUBMIT_FAILED"
    assert await store.has_active_temp_resource_owners(resource.resource_id, datetime.now(UTC)) is False
    assert await store.list_due_temp_resources(datetime.now(UTC) + timedelta(days=1), limit=10) == (resource,)


async def test_failed_batch_child_registration_is_removed_so_expansion_can_create_and_enqueue_it_again() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker)
    resource = await managed_resource(store, "batch-child-registration")
    child_kwargs = {
        "batch_id": "batch-child-registration",
        "source_identity": "openlist:/mount/Season/a.mkv",
        "source_path": "/mount/Season/a.mkv",
        "target_cid": "0",
        "target_type": "115_normal",
        "provider": "quark_share",
        "source_disposition": SourceDisposition.TEMPORARY_READONLY_MOUNT,
        "source_temp_resource_id": resource.resource_id,
        "source_temp_resource_version": resource.lifecycle_version,
    }
    worker.fail = True

    with pytest.raises(RuntimeError, match="task enqueue failed"):
        await service.create_batch_child_task(**child_kwargs)

    tasks_after_failure, _cursor = await store.list_tasks(limit=10, cursor=None, status=None)
    assert tasks_after_failure == ()
    assert await store.has_active_temp_resource_owners(resource.resource_id, datetime.now(UTC)) is False

    worker.fail = False
    receipt = await service.create_batch_child_task(**child_kwargs)

    saved = await store.get_task(receipt.task_id)
    assert saved is not None and saved.status is TaskStatus.PENDING
    assert worker.enqueued == [receipt.task_id]
    assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.task_id, datetime.now(UTC)) is True


@pytest.mark.parametrize("compensation_failure", ["get", "update", "release"])
async def test_task_registration_compensation_failure_preserves_original_cancellation(
    compensation_failure: str,
) -> None:
    store = FailingTaskCompensationStore(compensation_failure)
    cancellation = asyncio.CancelledError()
    service = NetdiskRapidTaskService(store=store, worker=RaisingWorker(cancellation))
    resource = await managed_resource(store, f"compensation-{compensation_failure}")

    with pytest.raises(asyncio.CancelledError) as exc_info:
        await service.submit_managed_openlist_path(
            path="/mount/a.mkv",
            target_cid="0",
            target_type="115_normal",
            source_temp_resource_id=resource.resource_id,
            source_temp_resource_version=resource.lifecycle_version,
            provider="quark_share",
        )

    assert exc_info.value is cancellation
    assert any("task registration compensation also failed: RuntimeError" in note for note in cancellation.__notes__)
    assert await store.has_active_temp_resource_owners(resource.resource_id, datetime.now(UTC)) is False


async def test_retry_managed_task_reacquires_pending_resource_owner() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker)
    resource, receipt = await managed_task(service, store, "retry")
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.FAILED))
    await store.release_temp_resource_owner(resource.resource_id, receipt.task_id, resource.lifecycle_version)

    await service.retry_task(receipt.task_id)

    assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.task_id, datetime.now(UTC)) is True
    assert worker.enqueued == [receipt.task_id, receipt.task_id]


async def test_retry_task_clears_cancel_and_persists_attempt_before_real_worker_observes_new_run() -> None:
    store = RetryOrderStore("retry")
    runner = AttemptObservingRunner(store)
    worker = CountingWorker(usecase=runner)
    store.worker = worker
    service = NetdiskRapidTaskService(store=store, worker=worker)
    resource, receipt = await managed_task(service, store, "retry-order")
    await worker.join()
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.FAILED))
    await store.release_temp_resource_owner(resource.resource_id, receipt.task_id, resource.lifecycle_version)
    worker.request_cancel(receipt.task_id)
    store.baseline_enqueue_count = worker.enqueue_count
    store.armed = True

    retried = await service.retry_task(receipt.task_id)
    await worker.join()

    attempts = await store.list_attempts(receipt.task_id)
    phases = [attempt.phase for attempt in attempts]
    assert retried.status == "pending"
    assert (await store.get_task(receipt.task_id)).status is TaskStatus.PENDING
    assert runner.retry_cancel_values == [False]
    assert phases.index("retry") < phases.index("worker_run")
    assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.task_id, datetime.now(UTC)) is True
    await worker.drain_or_cancel()


async def test_retry_task_clears_cancel_before_stale_queue_item_can_release_new_owner() -> None:
    store, executor, runner, worker, service = await retry_race_runtime()
    resource, receipt = await managed_task(service, store, "retry-stale-item")
    runner.target_task_id = receipt.task_id
    await service.cancel_task(receipt.task_id)
    assert worker.is_cancel_requested(receipt.task_id) is True
    store.retry_owner_id = receipt.task_id
    store.release_blocker = executor.release_blocker
    store.stale_item_done = runner.stale_item_done

    try:
        retried = await service.retry_task(receipt.task_id)
        await asyncio.wait_for(executor.retry_started.wait(), timeout=1)

        assert retried.status == "pending"
        assert runner.target_observations[0] == (TaskStatus.CANCELLED, False)
        assert receipt.task_id not in executor.released_task_ids
        assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.task_id, datetime.now(UTC)) is True
    finally:
        executor.release_blocker.set()
        executor.release_retry.set()
        await asyncio.wait_for(worker.join(), timeout=1)
        await worker.drain_or_cancel()


async def test_retry_task_enqueue_failure_restores_cancel_after_clearing_old_run_marker() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    runner = AttemptObservingRunner(RetryOrderStore("retry"))
    worker = FailSecondEnqueueWorker(usecase=runner)
    service = NetdiskRapidTaskService(store=store, worker=worker)
    resource, receipt = await managed_task(service, store, "retry-enqueue-cancel")
    await worker.join()
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.FAILED))
    await store.release_temp_resource_owner(resource.resource_id, receipt.task_id, resource.lifecycle_version)
    worker.request_cancel(receipt.task_id)

    with pytest.raises(RuntimeError, match="task enqueue failed"):
        await service.retry_task(receipt.task_id)

    attempts = await store.list_attempts(receipt.task_id)
    assert (await store.get_task(receipt.task_id)).status is TaskStatus.FAILED
    assert [attempt.phase for attempt in attempts[-2:]] == ["retry", "retry_enqueue_failed"]
    assert worker.is_cancel_requested(receipt.task_id) is True
    assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.task_id, datetime.now(UTC)) is False
    await worker.drain_or_cancel()


async def test_retry_task_enqueue_failure_restores_terminal_state_attempts_and_owner() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker)
    resource, receipt = await managed_task(service, store, "retry-enqueue")
    await store.update_task(
        receipt.task_id,
        TransferTaskPatch(status=TaskStatus.FAILED, error_code="ORIGINAL", error_message="original failure"),
    )
    await store.release_temp_resource_owner(resource.resource_id, receipt.task_id, resource.lifecycle_version)
    original = await store.get_task(receipt.task_id)
    attempts_before = await store.list_attempts(receipt.task_id)
    worker.fail = True

    with pytest.raises(RuntimeError, match="task enqueue failed"):
        await service.retry_task(receipt.task_id)

    saved = await store.get_task(receipt.task_id)
    attempts = await store.list_attempts(receipt.task_id)
    assert saved.status is TaskStatus.FAILED
    assert saved.error_code == "TASK_RETRY_ENQUEUE_FAILED"
    assert saved.run_no == original.run_no + 1
    assert attempts[:-2] == attempts_before
    assert attempts[-2].phase == "retry"
    assert attempts[-1].phase == "retry_enqueue_failed"
    assert attempts[-1].run_no == saved.run_no
    assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.task_id, datetime.now(UTC)) is False
    assert worker.cleared == [receipt.task_id]

    worker.fail = False
    retried = await service.retry_task(receipt.task_id)
    assert retried.status == "pending"
    assert (await store.get_task(receipt.task_id)).run_no == original.run_no + 2


@pytest.mark.parametrize(
    ("cleanup_status", "expires_delta"),
    [("done", timedelta(hours=1)), ("failed", timedelta(hours=1)), ("pending", timedelta(seconds=-1))],
)
async def test_retry_managed_task_rejects_unavailable_resource(cleanup_status: str, expires_delta: timedelta) -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker)
    resource, receipt = await managed_task(service, store, "unavailable")
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.FAILED))
    await store.release_temp_resource_owner(resource.resource_id, receipt.task_id, resource.lifecycle_version)
    await store.upsert_temp_resource(replace(resource, cleanup_status=cleanup_status, expires_at=datetime.now(UTC) + expires_delta))
    enqueued_before = list(worker.enqueued)

    with pytest.raises(NetdiskRapidError) as exc:
        await service.retry_task(receipt.task_id)

    assert exc.value.code == "OPENLIST_TRANSFER_SOURCE_NOT_OWNED"
    assert (await store.get_task(receipt.task_id)).status is TaskStatus.FAILED
    assert worker.enqueued == enqueued_before


async def test_retry_cannot_acquire_owner_after_cleaner_has_claimed_resource_for_deletion() -> None:
    class BlockingCleanupAdapter:
        def __init__(self) -> None:
            self.started = asyncio.Event()
            self.finish = asyncio.Event()

        async def delete_temporary_storage(self, resource) -> None:
            self.started.set()
            await self.finish.wait()

    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker)
    resource, receipt = await managed_task(service, store, "cleanup-claim")
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.FAILED))
    adapter = BlockingCleanupAdapter()
    cleaner = ManagedSourceCleaner(store=store, cleanup_adapter=adapter)
    cleanup_task = asyncio.create_task(
        cleaner.cleanup(
            SimpleNamespace(
                resource_id=resource.resource_id,
                lifecycle_version=resource.lifecycle_version,
                release=None,
            ),
            receipt.task_id,
        )
    )
    await adapter.started.wait()

    with pytest.raises(NetdiskRapidError) as exc:
        await service.retry_task(receipt.task_id)

    assert exc.value.code == "OPENLIST_TRANSFER_SOURCE_NOT_OWNED"
    assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.task_id, datetime.now(UTC)) is False
    adapter.finish.set()
    await cleanup_task
    assert (await store.get_temp_resource(resource.resource_id)).cleanup_status == "done"


async def test_retry_managed_batch_reacquires_batch_and_child_owners() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    batch_worker = RecordingBatchWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker, batch_worker=batch_worker)
    resource, receipt = await managed_batch(service, store, "batch-retry")
    child = await service.create_batch_child_task(
        batch_id=receipt.batch_id,
        source_identity="openlist:/mount/Season/a.mkv",
        source_path="/mount/Season/a.mkv",
        target_cid="0",
        target_type="115_normal",
        provider="quark_share",
        source_disposition=SourceDisposition.TEMPORARY_READONLY_MOUNT,
        source_temp_resource_id=resource.resource_id,
        source_temp_resource_version=resource.lifecycle_version,
    )
    now = datetime.now(UTC)
    await store.update_task(child.task_id, TransferTaskPatch(status=TaskStatus.FAILED))
    await store.upsert_batch_item(
        BatchItemRecord(
            receipt.batch_id,
            child.task_id,
            "115_normal",
            "0",
            "/mount/Season/a.mkv",
            TaskStatus.FAILED,
            now,
            now,
            task_id=child.task_id,
        )
    )
    await store.update_batch(receipt.batch_id, BatchTaskPatch(status=BatchStatus.FAILED))
    await store.release_temp_resource_owner(resource.resource_id, receipt.batch_id, resource.lifecycle_version)
    await store.release_temp_resource_owner(resource.resource_id, child.task_id, resource.lifecycle_version)

    await service.retry_batch(receipt.batch_id)

    assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.batch_id, datetime.now(UTC)) is True
    assert await store.has_active_temp_resource_owner(resource.resource_id, child.task_id, datetime.now(UTC)) is True


async def test_retry_cancelled_batch_child_clears_cancel_and_persists_attempt_before_real_worker() -> None:
    store = RetryOrderStore("retry_batch")
    runner = AttemptObservingRunner(store)
    worker = CountingWorker(usecase=runner)
    store.worker = worker
    service = NetdiskRapidTaskService(store=store, worker=worker, batch_worker=RecordingBatchWorker())
    resource, receipt = await managed_batch(service, store, "batch-retry-order")
    child = await service.create_batch_child_task(
        batch_id=receipt.batch_id,
        source_identity="openlist:/mount/Season/cancelled.mkv",
        source_path="/mount/Season/cancelled.mkv",
        target_cid="0",
        target_type="115_normal",
        provider="quark_share",
        source_disposition=SourceDisposition.TEMPORARY_READONLY_MOUNT,
        source_temp_resource_id=resource.resource_id,
        source_temp_resource_version=resource.lifecycle_version,
    )
    await worker.join()
    now = datetime.now(UTC)
    await store.update_task(child.task_id, TransferTaskPatch(status=TaskStatus.CANCELLED))
    await store.upsert_batch_item(
        BatchItemRecord(
            receipt.batch_id,
            "openlist:/mount/Season/cancelled.mkv",
            "115_normal",
            "0",
            "/mount/Season/cancelled.mkv",
            TaskStatus.CANCELLED,
            now,
            now,
            task_id=child.task_id,
        )
    )
    await store.update_batch(receipt.batch_id, BatchTaskPatch(status=BatchStatus.CANCELLED))
    await store.release_temp_resource_owner(resource.resource_id, receipt.batch_id, resource.lifecycle_version)
    await store.release_temp_resource_owner(resource.resource_id, child.task_id, resource.lifecycle_version)
    worker.request_cancel(child.task_id)
    store.baseline_enqueue_count = worker.enqueue_count
    store.armed = True

    retried = await service.retry_batch(receipt.batch_id)
    await worker.join()

    attempts = await store.list_attempts(child.task_id)
    phases = [attempt.phase for attempt in attempts]
    assert retried.status == "pending"
    assert (await store.get_task(child.task_id)).status is TaskStatus.PENDING
    assert runner.retry_cancel_values == [False]
    assert phases.index("retry_batch") < phases.index("worker_run")
    assert await store.has_active_temp_resource_owner(resource.resource_id, child.task_id, datetime.now(UTC)) is True
    await worker.drain_or_cancel()


async def test_retry_batch_clears_child_cancel_before_stale_queue_item_can_release_new_owner() -> None:
    store, executor, runner, worker, service = await retry_race_runtime()
    resource, receipt = await managed_batch(service, store, "batch-stale-item")
    child = await service.create_batch_child_task(
        batch_id=receipt.batch_id,
        source_identity="openlist:/mount/Season/stale.mkv",
        source_path="/mount/Season/stale.mkv",
        target_cid="0",
        target_type="115_normal",
        provider="quark_share",
        source_disposition=SourceDisposition.TEMPORARY_READONLY_MOUNT,
        source_temp_resource_id=resource.resource_id,
        source_temp_resource_version=resource.lifecycle_version,
    )
    now = datetime.now(UTC)
    await store.upsert_batch_item(
        BatchItemRecord(
            receipt.batch_id,
            "openlist:/mount/Season/stale.mkv",
            "115_normal",
            "0",
            "/mount/Season/stale.mkv",
            TaskStatus.PENDING,
            now,
            now,
            task_id=child.task_id,
        )
    )
    runner.target_task_id = child.task_id
    await service.cancel_batch(receipt.batch_id)
    assert worker.is_cancel_requested(child.task_id) is True
    store.retry_owner_id = child.task_id
    store.release_blocker = executor.release_blocker
    store.stale_item_done = runner.stale_item_done

    try:
        retried = await service.retry_batch(receipt.batch_id)
        await asyncio.wait_for(executor.retry_started.wait(), timeout=1)

        assert retried.status == "pending"
        assert runner.target_observations[0] == (TaskStatus.CANCELLED, False)
        assert child.task_id not in executor.released_task_ids
        assert await store.has_active_temp_resource_owner(resource.resource_id, child.task_id, datetime.now(UTC)) is True
        assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.batch_id, datetime.now(UTC)) is True
    finally:
        executor.release_blocker.set()
        executor.release_retry.set()
        await asyncio.wait_for(worker.join(), timeout=1)
        await worker.drain_or_cancel()


async def test_retry_failed_managed_batch_enqueue_reacquires_batch_owner() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    batch_worker = RecordingBatchWorker()
    service = NetdiskRapidTaskService(store=store, worker=RecordingWorker(), batch_worker=batch_worker)
    resource, receipt = await managed_batch(service, store, "enqueue-retry")
    await store.update_batch(
        receipt.batch_id,
        BatchTaskPatch(
            status=BatchStatus.FAILED,
            expansion_status=BatchExpansionStatus.FAILED,
            error_code="BATCH_ENQUEUE_FAILED",
        ),
    )
    await store.release_temp_resource_owner(resource.resource_id, receipt.batch_id, resource.lifecycle_version)

    await service.retry_batch(receipt.batch_id)

    assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.batch_id, datetime.now(UTC)) is True
    assert batch_worker.enqueued == [receipt.batch_id, receipt.batch_id]


async def test_retry_batch_worker_enqueue_failure_restores_batch_and_owner() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    batch_worker = RecordingBatchWorker()
    worker = RecordingWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker, batch_worker=batch_worker)
    resource, receipt = await managed_batch(service, store, "batch-worker-failure")
    child = await service.create_batch_child_task(
        batch_id=receipt.batch_id,
        source_identity="openlist:/mount/Season/a.mkv",
        source_path="/mount/Season/a.mkv",
        target_cid="0",
        target_type="115_normal",
        provider="quark_share",
        source_disposition=SourceDisposition.TEMPORARY_READONLY_MOUNT,
        source_temp_resource_id=resource.resource_id,
        source_temp_resource_version=resource.lifecycle_version,
    )
    now = datetime.now(UTC)
    await store.update_task(child.task_id, TransferTaskPatch(status=TaskStatus.FAILED))
    await store.upsert_batch_item(
        BatchItemRecord(
            receipt.batch_id,
            child.task_id,
            "115_normal",
            "0",
            "/mount/Season/a.mkv",
            TaskStatus.FAILED,
            now,
            now,
            task_id=child.task_id,
        )
    )
    await store.release_temp_resource_owner(resource.resource_id, child.task_id, resource.lifecycle_version)
    await store.update_batch(
        receipt.batch_id,
        BatchTaskPatch(
            status=BatchStatus.FAILED,
            expansion_status=BatchExpansionStatus.FAILED,
            error_code="BATCH_ENQUEUE_FAILED",
            error_message="original enqueue failure",
        ),
    )
    await store.release_temp_resource_owner(resource.resource_id, receipt.batch_id, resource.lifecycle_version)
    original = await store.get_batch(receipt.batch_id)
    batch_worker.fail = True
    worker.enqueued.clear()

    with pytest.raises(RuntimeError, match="batch enqueue failed"):
        await service.retry_batch(receipt.batch_id)

    saved_batch = await store.get_batch(receipt.batch_id)
    saved_child = await store.get_task(child.task_id)
    assert saved_batch.status is BatchStatus.FAILED
    assert saved_batch.error_code == "BATCH_RETRY_ENQUEUE_FAILED"
    assert saved_batch.run_no == original.run_no + 1
    assert saved_child.status is TaskStatus.PENDING
    assert worker.enqueued == [child.task_id]
    assert await store.has_active_temp_resource_owner(resource.resource_id, child.task_id, datetime.now(UTC)) is True
    assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.batch_id, datetime.now(UTC)) is False

    batch_worker.fail = False
    retried = await service.retry_batch(receipt.batch_id)
    assert retried.status == "pending"
    assert (await store.get_batch(receipt.batch_id)).run_no == original.run_no + 2
    assert worker.enqueued == [child.task_id]


async def test_retry_batch_child_enqueue_failure_restores_all_snapshots_and_owners() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    batch_worker = RecordingBatchWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker, batch_worker=batch_worker)
    resource, receipt = await managed_batch(service, store, "child-enqueue-failure")
    children = []
    now = datetime.now(UTC)
    for name in ("a.mkv", "b.mkv"):
        identity = f"openlist:/mount/Season/{name}"
        child = await service.create_batch_child_task(
            batch_id=receipt.batch_id,
            source_identity=identity,
            source_path=f"/mount/Season/{name}",
            target_cid="0",
            target_type="115_normal",
            provider="quark_share",
            source_disposition=SourceDisposition.TEMPORARY_READONLY_MOUNT,
            source_temp_resource_id=resource.resource_id,
            source_temp_resource_version=resource.lifecycle_version,
        )
        children.append(child)
        await store.update_task(
            child.task_id,
            TransferTaskPatch(status=TaskStatus.FAILED, error_code="ORIGINAL", error_message=f"{name} failed"),
        )
        await store.upsert_batch_item(
            BatchItemRecord(
                receipt.batch_id,
                identity,
                "115_normal",
                "0",
                f"/mount/Season/{name}",
                TaskStatus.FAILED,
                now,
                now,
                task_id=child.task_id,
                error_code="ORIGINAL",
                error_message=f"{name} failed",
            )
        )
        await store.release_temp_resource_owner(resource.resource_id, child.task_id, resource.lifecycle_version)
    await store.update_batch(
        receipt.batch_id,
        BatchTaskPatch(status=BatchStatus.FAILED, error_code="ORIGINAL", error_message="children failed"),
    )
    await store.release_temp_resource_owner(resource.resource_id, receipt.batch_id, resource.lifecycle_version)
    original_batch = await store.get_batch(receipt.batch_id)
    original_tasks = {child.task_id: await store.get_task(child.task_id) for child in children}
    original_attempts = {child.task_id: await store.list_attempts(child.task_id) for child in children}
    worker.enqueued.clear()
    worker.fail_on = 2

    with pytest.raises(RuntimeError, match="child enqueue failed"):
        await service.retry_batch(receipt.batch_id)

    saved_batch = await store.get_batch(receipt.batch_id)
    saved_items = await store.list_batch_items(receipt.batch_id)
    saved_tasks = {child.task_id: await store.get_task(child.task_id) for child in children}
    saved_attempts = {child.task_id: await store.list_attempts(child.task_id) for child in children}
    assert saved_batch.status is BatchStatus.FAILED
    assert saved_batch.error_code == "BATCH_RETRY_ENQUEUE_FAILED"
    assert saved_batch.run_no == original_batch.run_no + 1
    assert [item.status for item in saved_items] == [TaskStatus.PENDING, TaskStatus.FAILED]
    assert saved_tasks[children[0].task_id].status is TaskStatus.PENDING
    assert saved_tasks[children[1].task_id].status is TaskStatus.FAILED
    assert saved_tasks[children[1].task_id].error_code == "TASK_RETRY_ENQUEUE_FAILED"
    assert saved_attempts[children[0].task_id][:-1] == original_attempts[children[0].task_id]
    assert saved_attempts[children[0].task_id][-1].phase == "retry_batch"
    assert saved_attempts[children[1].task_id][:-2] == original_attempts[children[1].task_id]
    assert saved_attempts[children[1].task_id][-2].phase == "retry_batch"
    assert saved_attempts[children[1].task_id][-1].phase == "retry_enqueue_failed"
    assert await store.has_active_temp_resource_owner(resource.resource_id, children[0].task_id, datetime.now(UTC)) is True
    assert await store.has_active_temp_resource_owner(resource.resource_id, children[1].task_id, datetime.now(UTC)) is False
    assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.batch_id, datetime.now(UTC)) is False

    worker.fail_on = None
    assert (await service.retry_batch(receipt.batch_id)).status == "pending"
    assert (await store.get_task(children[0].task_id)).run_no == original_tasks[children[0].task_id].run_no + 1
    assert (await store.get_task(children[1].task_id)).status is TaskStatus.PENDING


async def test_resume_cancel_requested_managed_task_releases_owner() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker)
    resource, receipt = await managed_task(service, store, "resume-cancel")
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.CANCEL_REQUESTED))

    resumed = await service.resume_pending_and_interrupted()

    assert resumed == ()
    assert (await store.get_task(receipt.task_id)).status is TaskStatus.CANCELLED
    assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.task_id, datetime.now(UTC)) is False
    assert (await store.get_temp_resource(resource.resource_id)).cleanup_status == "pending"
    assert worker.enqueued == [receipt.task_id]


async def test_submit_rejects_stale_live_lease_version_after_same_id_rebuild() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    service = NetdiskRapidTaskService(store=store, worker=RecordingWorker())
    now = datetime.now(UTC)
    lifecycle_a = await store.upsert_temp_resource(
        TemporaryResourceRecord(
            "openlist-dynamic:quark_share:submit-aba",
            "openlist_storage",
            "quark_share",
            "/mount",
            "storage-a",
            "source-1",
            now - timedelta(seconds=1),
            "pending",
        )
    )
    claimed = await store.claim_temp_resource_cleanup(lifecycle_a.resource_id, now, now + timedelta(minutes=1))
    await store.mark_temp_cleanup_done(lifecycle_a.resource_id, claimed.cleanup_claim_token)
    lifecycle_b = await store.upsert_temp_resource(
        replace(
            lifecycle_a,
            file_id="storage-b",
            expires_at=now + timedelta(hours=1),
            cleanup_status="pending",
            cleanup_claim_expires_at=None,
            cleanup_claim_token=None,
        )
    )

    with pytest.raises(NetdiskRapidError) as exc_info:
        await service.submit_managed_openlist_path(
            path="/mount/a.mkv",
            target_cid="0",
            target_type="115_normal",
            source_temp_resource_id=lifecycle_a.resource_id,
            source_temp_resource_version=lifecycle_a.lifecycle_version,
            provider="quark_share",
        )

    assert exc_info.value.code == "OPENLIST_TRANSFER_SOURCE_NOT_OWNED"
    assert await store.has_active_temp_resource_owners(lifecycle_b.resource_id, now) is False


async def test_batch_child_legacy_missing_version_does_not_bind_v1_resource() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    service = NetdiskRapidTaskService(store=store, worker=RecordingWorker())
    now = datetime.now(UTC)
    resource = await store.upsert_temp_resource(
        TemporaryResourceRecord(
            "openlist-dynamic:quark_share:legacy-batch-child",
            "openlist_storage",
            "quark_share",
            "/mount",
            "storage-1",
            "source-1",
            now + timedelta(hours=1),
            "pending",
        )
    )

    with pytest.raises(NetdiskRapidError) as exc_info:
        await service.create_batch_child_task(
            batch_id="legacy-batch",
            source_identity="openlist:/mount/a.mkv",
            source_path="/mount/a.mkv",
            target_cid="0",
            target_type="115_normal",
            provider="quark_share",
            source_disposition=SourceDisposition.TEMPORARY_READONLY_MOUNT,
            source_temp_resource_id=resource.resource_id,
            source_temp_resource_version=None,
        )

    assert exc_info.value.code == "OPENLIST_TRANSFER_SOURCE_NOT_OWNED"
    assert await store.has_active_temp_resource_owners(resource.resource_id, now) is False


async def test_resume_secret_unavailable_managed_task_releases_owner() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker)
    resource, receipt = await managed_task(service, store, "resume-secret", password="secret")
    persisted = await store.get_task(receipt.task_id)
    await store.create_task(replace(persisted, source_password=None, source_password_required=True))

    resumed = await service.resume_pending_and_interrupted()

    saved = await store.get_task(receipt.task_id)
    assert resumed == ()
    assert saved.status is TaskStatus.FAILED
    assert saved.error_code == "TASK_SECRET_UNAVAILABLE_AFTER_RESTART"
    assert await store.has_active_temp_resource_owner(resource.resource_id, receipt.task_id, datetime.now(UTC)) is False
    assert (await store.get_temp_resource(resource.resource_id)).cleanup_status == "pending"
    assert worker.enqueued == [receipt.task_id]
