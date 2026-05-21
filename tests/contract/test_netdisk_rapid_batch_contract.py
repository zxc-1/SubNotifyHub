from __future__ import annotations

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import BatchStatus, BatchTaskPatch, TaskStatus, TransferTaskPatch
from services.netdisk_rapid.options import RapidBatchOptions, RapidOptions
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


async def test_directory_submit_returns_batch_receipt_without_waiting_for_expansion() -> None:
    service = NetdiskRapidTaskService(store=AsyncInMemoryNetdiskRapidStore(), worker=RecordingWorker())

    receipt = await service.submit_openlist_directory(path="/movies", target_cid="0", target_type="115_normal", options=RapidBatchOptions())

    assert receipt.kind == "batch"
    assert receipt.total_count is None
    assert receipt.discovered_count == 0
    assert receipt.expansion_status == "pending"


async def test_batch_retry_cancel_and_running_child_cancel_contract() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    worker = RecordingWorker()
    service = NetdiskRapidTaskService(store=store, worker=worker)
    receipt = await service.submit_openlist_directory(path="/movies", target_cid="0", target_type="115_normal", options=RapidBatchOptions())
    child = await service.submit_openlist_path(path="/movies/a.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(child.task_id, TransferTaskPatch(status=TaskStatus.HASHING))
    record = await store.get_task(child.task_id)
    await store.create_task(record.__class__(**{**record.__dict__, "batch_id": receipt.batch_id}))

    await store.update_batch(receipt.batch_id, BatchTaskPatch(status=BatchStatus.RUNNING))
    view = await service.cancel_batch(receipt.batch_id)

    assert view.status == "cancel_requested"
    assert child.task_id in worker.cancelled

    with pytest.raises(NetdiskRapidError) as running_exc:
        await service.retry_batch(receipt.batch_id)
    assert running_exc.value.code == "BATCH_ALREADY_RUNNING"

    await store.update_batch(receipt.batch_id, BatchTaskPatch(status=BatchStatus.PARTIAL_SUCCESS))
    retried = await service.retry_batch(receipt.batch_id)
    assert retried.status == "pending"
