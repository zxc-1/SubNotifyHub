from __future__ import annotations

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import BatchStatus, BatchTaskPatch, TaskStatus, TransferTaskPatch
from services.netdisk_rapid.options import RapidBatchOptions, RapidGlobalOptions, RapidOptions
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class RecordingWorker:
    def __init__(self) -> None:
        self.enqueued: list[str] = []
        self.cancelled: list[str] = []

    async def enqueue_task(self, task_id: str) -> None:
        self.enqueued.append(task_id)

    def request_cancel(self, task_id: str) -> None:
        self.cancelled.append(task_id)


async def service() -> tuple[NetdiskRapidTaskService, AsyncInMemoryNetdiskRapidStore, RecordingWorker]:
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    return NetdiskRapidTaskService(store=store, worker=worker, global_options=RapidGlobalOptions()), store, worker


async def test_submit_share_creates_pending_task_receipt_and_view():
    svc, store, worker = await service()

    receipt = await svc.submit_share(raw_url="https://115.com/s/swn123", password="pw", target_cid="0", target_type="115_normal", options=RapidOptions())

    assert receipt.kind == "task"
    assert receipt.status == "pending"
    assert worker.enqueued == [receipt.task_id]
    record = await store.get_task(receipt.task_id)
    assert record.status is TaskStatus.PENDING
    view = await svc.get_task(receipt.task_id)
    assert view.task_id == receipt.task_id
    assert view.transfer_mode is None
    assert view.error_code is None
    assert not hasattr(view, "source_password")


async def test_submit_share_persists_safe_metadata_and_effective_options_without_plain_password():
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    svc = NetdiskRapidTaskService(
        store=store,
        worker=worker,
        global_options=RapidGlobalOptions(
            allow_hybrid_hash=True,
            hybrid_max_bytes=1000,
            upload_fallback_enabled=True,
            upload_fallback_max_bytes=500,
        ),
    )

    receipt = await svc.submit_share(
        raw_url="https://115.com/s/swn123",
        password="secret-code",
        target_cid="0",
        target_type="115_normal",
        options=RapidOptions(
            allow_hybrid_hash=True,
            allow_upload_fallback=True,
            hybrid_max_bytes=2000,
            upload_fallback_max_bytes=900,
        ),
    )

    record = await store.get_task(receipt.task_id)
    assert record.source_password_required is True
    assert record.source_share_id is None
    assert record.allow_hybrid_hash is True
    assert record.hybrid_max_bytes == 1000
    assert record.allow_upload_fallback is True
    assert record.upload_fallback_max_bytes == 500
    assert "secret-code" not in repr(record)


async def test_submit_openlist_share_keeps_share_id_entry_path_and_password_out_of_task_view():
    svc, store, _worker = await service()

    receipt = await svc.submit_openlist_share(
        share_id="open-share-id",
        password="share-pass",
        entry_path="/movie/a.mkv",
        target_cid="0",
        target_type="115_normal",
        options=RapidOptions(),
    )

    record = await store.get_task(receipt.task_id)
    assert record.source_type == "openlist_share"
    assert record.source_share_id == "open-share-id"
    assert record.source_path == "/movie/a.mkv"
    assert record.source_password_required is True
    assert "share-pass" not in repr(record)
    view = await svc.get_task(receipt.task_id)
    assert not hasattr(view, "source_password")


async def test_retry_task_reuses_id_increments_run_no_and_appends_attempt():
    svc, store, worker = await service()
    receipt = await svc.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.FAILED, error_code="ERR"))

    retried = await svc.retry_task(receipt.task_id)

    assert retried.task_id == receipt.task_id
    assert (await store.get_task(receipt.task_id)).run_no == 2
    assert [attempt.phase for attempt in await store.list_attempts(receipt.task_id)] == ["submit", "retry"]
    assert worker.enqueued == [receipt.task_id, receipt.task_id]


async def test_retry_task_rejects_success_and_running_states():
    svc, store, _worker = await service()
    receipt = await svc.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.SUCCESS))
    with pytest.raises(NetdiskRapidError) as success_exc:
        await svc.retry_task(receipt.task_id)
    assert success_exc.value.code == "TASK_RETRY_NOT_ALLOWED"

    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.RAPIDING))
    with pytest.raises(NetdiskRapidError) as running_exc:
        await svc.retry_task(receipt.task_id)
    assert running_exc.value.code == "TASK_ALREADY_RUNNING"


async def test_cancel_task_marks_pending_cancelled_and_running_cancel_requested():
    svc, store, worker = await service()
    pending = await svc.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    pending_view = await svc.cancel_task(pending.task_id)
    assert pending_view.status == "cancelled"

    running = await svc.submit_openlist_path(path="/b.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(running.task_id, TransferTaskPatch(status=TaskStatus.HASHING))
    running_view = await svc.cancel_task(running.task_id)
    assert running_view.status == "cancel_requested"
    assert running.task_id in worker.cancelled


async def test_batch_create_get_retry_cancel_semantics():
    svc, store, worker = await service()
    receipt = await svc.submit_openlist_directory(path="/dir", target_cid="0", target_type="115_normal", options=RapidBatchOptions())
    assert receipt.total_count is None
    assert receipt.discovered_count == 0

    batch = await svc.get_batch(receipt.batch_id)
    assert batch.expansion_status == "pending"

    await store.update_batch(receipt.batch_id, BatchTaskPatch(status=BatchStatus.SUCCESS))
    with pytest.raises(NetdiskRapidError) as success_exc:
        await svc.retry_batch(receipt.batch_id)
    assert success_exc.value.code == "BATCH_RETRY_NOT_ALLOWED"

    await store.update_batch(receipt.batch_id, BatchTaskPatch(status=BatchStatus.FAILED))
    retried = await svc.retry_batch(receipt.batch_id)
    assert retried.status == "pending"
    assert (await store.get_batch(receipt.batch_id)).run_no == 2

    cancelled = await svc.cancel_batch(receipt.batch_id)
    assert cancelled.status == "cancelled"


async def test_resume_pending_and_interrupted_requeues_same_tasks():
    svc, store, worker = await service()
    pending = await svc.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    running = await svc.submit_openlist_path(path="/b.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(running.task_id, TransferTaskPatch(status=TaskStatus.HASHING))
    worker.enqueued.clear()

    resumed = await svc.resume_pending_and_interrupted()

    assert set(resumed) == {pending.task_id, running.task_id}
    assert worker.enqueued == [pending.task_id, running.task_id]
    assert (await store.get_task(running.task_id)).run_no == 2
    assert [attempt.phase for attempt in await store.list_attempts(running.task_id)][-1] == "resume"
