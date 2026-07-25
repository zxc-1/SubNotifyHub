from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    BatchItemRecord,
    BatchStatus,
    BatchTaskPatch,
    TaskStatus,
    TemporaryResourceRecord,
    TransferMode,
    TransferTaskPatch,
)
from services.netdisk_rapid.options import RapidBatchOptions, RapidGlobalOptions, RapidOptions
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class RecordingWorker:
    def __init__(self) -> None:
        self.enqueued: list[str] = []
        self.cancelled: list[str] = []
        self.cleared: list[str] = []

    async def enqueue_task(self, task_id: str) -> None:
        self.enqueued.append(task_id)

    def request_cancel(self, task_id: str) -> None:
        self.cancelled.append(task_id)

    def clear_cancel(self, task_id: str) -> None:
        self.cleared.append(task_id)


class SmallPageTaskStore(AsyncInMemoryNetdiskRapidStore):
    async def list_tasks(
        self,
        *,
        limit: int,
        cursor: str | None,
        status: str | None,
    ):
        return await super().list_tasks(limit=min(limit, 2), cursor=cursor, status=status)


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


async def test_submit_owned_openlist_path_persists_internal_resource_identity_only():
    svc, store, worker = await service()
    now = datetime.now(UTC)
    await store.upsert_temp_resource(
        TemporaryResourceRecord(
            resource_id="quark-saved:task",
            resource_type="provider_saved_share",
            provider="quark_share",
            mount_path="/夸克网盘/SubNotifyHub-Rapid-task",
            file_id="folder-1",
            source_identity="quark-share:source",
            expires_at=now + timedelta(hours=1),
            cleanup_status="pending",
        )
    )

    receipt = await svc.submit_owned_openlist_path(
        path="/夸克网盘/SubNotifyHub-Rapid-task/Movie.mkv",
        target_cid="0",
        target_type="115_normal",
        options=RapidOptions(allow_upload_fallback=True),
        owned_temp_resource_id="quark-saved:task",
    )

    record = await store.get_task(receipt.task_id)
    assert record.owned_temp_resource_id == "quark-saved:task"
    assert await store.has_active_temp_resource_owner("quark-saved:task", receipt.task_id, now)
    assert worker.enqueued == [receipt.task_id]
    view = await svc.get_task(receipt.task_id)
    assert not hasattr(view, "owned_temp_resource_id")
    assert not hasattr(view, "openlist_move_task_id")


async def test_submit_owned_openlist_path_rejects_blank_resource_identity():
    svc, _store, _worker = await service()

    with pytest.raises(NetdiskRapidError) as exc:
        await svc.submit_owned_openlist_path(
            path="/夸克网盘/SubNotifyHub-Rapid-task/Movie.mkv",
            target_cid="0",
            target_type="115_normal",
            options=RapidOptions(),
            owned_temp_resource_id="  ",
        )

    assert exc.value.code == "OPENLIST_MOVE_SOURCE_NOT_OWNED"


async def test_submit_owned_openlist_path_rejects_unknown_resource_identity():
    svc, store, worker = await service()

    with pytest.raises(NetdiskRapidError) as exc:
        await svc.submit_owned_openlist_path(
            path="/夸克网盘/SubNotifyHub-Rapid-task/Movie.mkv",
            target_cid="0",
            target_type="115_normal",
            options=RapidOptions(),
            owned_temp_resource_id="missing-resource",
        )

    assert exc.value.code == "OPENLIST_MOVE_SOURCE_NOT_OWNED"
    assert await store.list_tasks(limit=10, cursor=None, status=None) == ((), None)
    assert worker.enqueued == []


async def test_retry_task_reuses_id_increments_run_no_and_appends_attempt():
    svc, store, worker = await service()
    receipt = await svc.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.FAILED, error_code="ERR"))

    retried = await svc.retry_task(receipt.task_id)

    assert retried.task_id == receipt.task_id
    task = await store.get_task(receipt.task_id)
    assert task.run_no == 2
    assert task.error_code is None
    assert task.error_message is None
    assert [attempt.phase for attempt in await store.list_attempts(receipt.task_id)] == ["submit", "retry"]
    assert worker.enqueued == [receipt.task_id, receipt.task_id]
    assert worker.cleared == [receipt.task_id]


async def test_retry_move_task_marks_remote_retry_without_clearing_task_id():
    svc, store, worker = await service()
    receipt = await svc.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(
        receipt.task_id,
        TransferTaskPatch(
            status=TaskStatus.FAILED,
            transfer_mode=TransferMode.OPENLIST_MOVE,
            openlist_move_task_id="move-1",
        ),
    )

    await svc.retry_task(receipt.task_id)

    task = await store.get_task(receipt.task_id)
    assert task.openlist_move_task_id == "move-1"
    assert task.openlist_move_retry_requested is True
    assert worker.enqueued == [receipt.task_id, receipt.task_id]


async def test_resume_moving_task_keeps_remote_move_binding():
    svc, store, worker = await service()
    receipt = await svc.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(
        receipt.task_id,
        TransferTaskPatch(
            status=TaskStatus.MOVING,
            transfer_mode=TransferMode.OPENLIST_MOVE,
            openlist_move_task_id="move-1",
            openlist_move_source_path="/夸克网盘/tmp/a.mkv",
            openlist_move_target_path="/115网盘",
        ),
    )

    resumed = await svc.resume_pending_and_interrupted()

    task = await store.get_task(receipt.task_id)
    assert resumed == (receipt.task_id,)
    assert task.status is TaskStatus.PENDING
    assert task.openlist_move_task_id == "move-1"
    assert task.openlist_move_source_path == "/夸克网盘/tmp/a.mkv"
    assert task.openlist_move_target_path == "/115网盘"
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
    assert pending.task_id in worker.cancelled

    running = await svc.submit_openlist_path(path="/b.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(running.task_id, TransferTaskPatch(status=TaskStatus.HASHING))
    running_view = await svc.cancel_task(running.task_id)
    assert running_view.status == "cancel_requested"
    assert running.task_id in worker.cancelled


async def test_cancel_task_is_idempotent_for_terminal_task_without_extra_attempt():
    svc, store, worker = await service()
    receipt = await svc.submit_openlist_path(path="/done.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.SUCCESS))
    attempts_before = await store.list_attempts(receipt.task_id)

    view = await svc.cancel_task(receipt.task_id)

    assert view.status == "success"
    assert await store.list_attempts(receipt.task_id) == attempts_before
    assert receipt.task_id not in worker.cancelled


async def test_retry_batch_resets_child_task_and_requeues_retryable_children():
    svc, store, worker = await service()
    receipt = await svc.submit_openlist_directory(path="/dir", target_cid="0", target_type="115_normal", options=RapidBatchOptions())
    child = await svc.create_batch_child_task(
        batch_id=receipt.batch_id,
        source_identity="openlist:/dir/a.mkv",
        source_path="/dir/a.mkv",
        target_cid="0",
        target_type="115_normal",
    )
    now = datetime.now(UTC)
    await store.upsert_batch_item(
        BatchItemRecord(
            receipt.batch_id,
            "openlist:/dir/a.mkv",
            "115_normal",
            "0",
            "/dir/a.mkv",
            TaskStatus.FAILED,
            now,
            now,
            task_id=child.task_id,
            error_code="ERR",
            error_message="boom",
        )
    )
    await store.update_task(
        child.task_id,
        TransferTaskPatch(
            status=TaskStatus.FAILED,
            transfer_mode=TransferMode.OPENLIST_MOVE,
            error_code="ERR",
            error_message="boom",
            openlist_move_task_id="move-1",
        ),
    )
    await store.update_batch(receipt.batch_id, BatchTaskPatch(status=BatchStatus.PARTIAL_SUCCESS))
    worker.enqueued.clear()

    retried = await svc.retry_batch(receipt.batch_id)

    assert retried.status == "pending"
    task = await store.get_task(child.task_id)
    assert task.status is TaskStatus.PENDING
    assert task.run_no == 2
    assert task.error_code is None
    assert task.error_message is None
    assert task.openlist_move_task_id == "move-1"
    assert task.openlist_move_retry_requested is True
    assert worker.cleared == [child.task_id]
    assert worker.enqueued == [child.task_id]
    assert [attempt.phase for attempt in await store.list_attempts(child.task_id)][-1] == "retry_batch"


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

    await store.update_batch(receipt.batch_id, BatchTaskPatch(status=BatchStatus.FAILED, error_code="ERR", error_message="boom"))
    retried = await svc.retry_batch(receipt.batch_id)
    assert retried.status == "pending"
    batch = await store.get_batch(receipt.batch_id)
    assert batch.run_no == 2
    assert batch.error_code is None
    assert batch.error_message is None

    cancelled = await svc.cancel_batch(receipt.batch_id)
    assert cancelled.status == "cancelled"


async def test_cancel_batch_scans_all_task_pages_for_children():
    store = SmallPageTaskStore()
    worker = RecordingWorker()
    svc = NetdiskRapidTaskService(store=store, worker=worker, global_options=RapidGlobalOptions())
    batch = await svc.submit_openlist_directory(path="/dir", target_cid="0", target_type="115_normal", options=RapidBatchOptions())
    children = [
        await svc.create_batch_child_task(
            batch_id=batch.batch_id,
            source_identity=f"openlist:/dir/page-{index}.mkv",
            source_path=f"/dir/page-{index}.mkv",
            target_cid="0",
            target_type="115_normal",
        )
        for index in range(5)
    ]
    worker.cancelled.clear()

    cancelled = await svc.cancel_batch(batch.batch_id)

    assert cancelled.status == "cancelled"
    assert worker.cancelled == [child.task_id for child in children]
    assert [await store.get_task(child.task_id) for child in children]
    assert [(await store.get_task(child.task_id)).status for child in children] == [TaskStatus.CANCELLED] * 5


async def test_cancel_batch_appends_cancel_attempt_for_pending_child_tasks():
    svc, store, _worker = await service()
    batch = await svc.submit_openlist_directory(path="/dir", target_cid="0", target_type="115_normal", options=RapidBatchOptions())
    child = await svc.create_batch_child_task(
        batch_id=batch.batch_id,
        source_identity="openlist:/dir/a.mkv",
        source_path="/dir/a.mkv",
        target_cid="0",
        target_type="115_normal",
    )

    await svc.cancel_batch(batch.batch_id)

    assert [attempt.phase for attempt in await store.list_attempts(child.task_id)] == ["submit", "cancel_batch"]


async def test_cancel_batch_appends_cancel_attempt_for_running_child_tasks():
    svc, store, _worker = await service()
    batch = await svc.submit_openlist_directory(path="/dir", target_cid="0", target_type="115_normal", options=RapidBatchOptions())
    child = await svc.create_batch_child_task(
        batch_id=batch.batch_id,
        source_identity="openlist:/dir/running.mkv",
        source_path="/dir/running.mkv",
        target_cid="0",
        target_type="115_normal",
    )
    await store.update_task(child.task_id, TransferTaskPatch(status=TaskStatus.HASHING))

    await svc.cancel_batch(batch.batch_id)

    task = await store.get_task(child.task_id)
    assert task.status is TaskStatus.CANCEL_REQUESTED
    assert [attempt.phase for attempt in await store.list_attempts(child.task_id)] == ["submit", "cancel_batch"]


async def test_cancel_batch_marks_running_batch_items_cancel_requested():
    svc, store, _worker = await service()
    batch = await svc.submit_openlist_directory(path="/dir", target_cid="0", target_type="115_normal", options=RapidBatchOptions())
    child = await svc.create_batch_child_task(
        batch_id=batch.batch_id,
        source_identity="openlist:/dir/item-running.mkv",
        source_path="/dir/item-running.mkv",
        target_cid="0",
        target_type="115_normal",
    )
    now = datetime.now(UTC)
    await store.upsert_batch_item(
        BatchItemRecord(
            batch.batch_id,
            "openlist:/dir/item-running.mkv",
            "115_normal",
            "0",
            "/dir/item-running.mkv",
            TaskStatus.HASHING,
            now,
            now,
            task_id=child.task_id,
        )
    )
    await store.update_task(child.task_id, TransferTaskPatch(status=TaskStatus.HASHING))

    await svc.cancel_batch(batch.batch_id)

    item = (await store.list_batch_items(batch.batch_id))[0]
    assert item.status is TaskStatus.CANCEL_REQUESTED


async def test_create_batch_child_task_finds_existing_child_across_task_pages():
    store = SmallPageTaskStore()
    worker = RecordingWorker()
    svc = NetdiskRapidTaskService(store=store, worker=worker, global_options=RapidGlobalOptions())
    batch = await svc.submit_openlist_directory(path="/dir", target_cid="0", target_type="115_normal", options=RapidBatchOptions())
    children = [
        await svc.create_batch_child_task(
            batch_id=batch.batch_id,
            source_identity=f"openlist:/dir/page-{index}.mkv",
            source_path=f"/dir/page-{index}.mkv",
            target_cid="0",
            target_type="115_normal",
        )
        for index in range(5)
    ]
    worker.enqueued.clear()

    reused = await svc.create_batch_child_task(
        batch_id=batch.batch_id,
        source_identity="openlist:/dir/page-4.mkv",
        source_path="/dir/page-4.mkv",
        target_cid="0",
        target_type="115_normal",
    )

    assert reused.task_id == children[4].task_id
    assert worker.enqueued == [children[4].task_id]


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


async def test_resume_pending_and_interrupted_scans_all_task_pages():
    store = SmallPageTaskStore()
    worker = RecordingWorker()
    svc = NetdiskRapidTaskService(store=store, worker=worker, global_options=RapidGlobalOptions())
    receipts = [
        await svc.submit_openlist_path(path=f"/page-{index}.mkv", target_cid="0", target_type="115_normal", options=RapidOptions()) for index in range(5)
    ]
    worker.enqueued.clear()

    resumed = await svc.resume_pending_and_interrupted()

    assert list(resumed) == [receipt.task_id for receipt in receipts]
    assert worker.enqueued == [receipt.task_id for receipt in receipts]


async def test_resume_does_not_requeue_cancel_requested_task():
    svc, store, worker = await service()
    receipt = await svc.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.CANCEL_REQUESTED))
    worker.enqueued.clear()

    resumed = await svc.resume_pending_and_interrupted()

    assert resumed == ()
    assert worker.enqueued == []
    assert (await store.get_task(receipt.task_id)).status is TaskStatus.CANCELLED
    assert [attempt.phase for attempt in await store.list_attempts(receipt.task_id)][-1] == "resume_cancelled"


async def test_resume_fails_secret_required_task_when_plain_secret_is_missing():
    svc, store, worker = await service()
    receipt = await svc.submit_share(raw_url="https://115.com/s/swn123", password="pw", target_cid="0", target_type="115_normal", options=RapidOptions())
    record = await store.get_task(receipt.task_id)
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.HASHING))
    await store.create_task(record.__class__(**{**record.__dict__, "status": TaskStatus.HASHING, "source_password": None, "source_password_required": True}))
    worker.enqueued.clear()

    resumed = await svc.resume_pending_and_interrupted()

    task = await store.get_task(receipt.task_id)
    assert resumed == ()
    assert worker.enqueued == []
    assert task.status is TaskStatus.FAILED
    assert task.error_code == "TASK_SECRET_UNAVAILABLE_AFTER_RESTART"


async def test_new_service_instances_do_not_reuse_task_ids_on_same_store():
    _svc, store, _worker = await service()
    first_worker = RecordingWorker()
    first = NetdiskRapidTaskService(store=store, worker=first_worker)
    second_worker = RecordingWorker()
    second = NetdiskRapidTaskService(store=store, worker=second_worker)

    first_receipt = await first.submit_openlist_path(path="/a.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())
    second_receipt = await second.submit_openlist_path(path="/b.mkv", target_cid="0", target_type="115_normal", options=RapidOptions())

    assert first_receipt.task_id != second_receipt.task_id


async def test_submit_multi_target_creates_one_child_task_per_target():
    svc, store, worker = await service()

    receipt = await svc.submit_multi_target(
        source_type="openlist_path",
        source_path="/movie.mkv",
        provider="openlist",
        source_identity="openlist:path:movie",
        targets=[("115_normal", "0"), ("115_normal", "123")],
        options=RapidOptions(),
    )

    assert receipt.kind == "batch"
    assert receipt.status == "pending"
    assert receipt.expansion_status == "pending"
    assert receipt.total_count == 2
    assert receipt.discovered_count == 2

    tasks, _next = await store.list_tasks(limit=50, cursor=None, status=None)
    batch_children = [task for task in tasks if task.batch_id == receipt.batch_id]
    assert len(batch_children) == 2
    assert {task.target_cid for task in batch_children} == {"0", "123"}
    assert all(task.source_identity == "openlist:path:movie" for task in batch_children)
    assert all(task.source_path == "/movie.mkv" for task in batch_children)
    assert len(worker.enqueued) == 2


async def test_submit_multi_target_rejects_duplicate_targets_before_creating_tasks():
    svc, store, worker = await service()

    with pytest.raises(NetdiskRapidError) as exc:
        await svc.submit_multi_target(
            source_type="openlist_path",
            source_path="/movie.mkv",
            provider="openlist",
            source_identity="openlist:path:movie",
            targets=[("115_normal", "0"), ("115_normal", "0")],
            options=RapidOptions(),
        )

    assert exc.value.code == "RAPID_TARGET_DUPLICATED"
    tasks, _next = await store.list_tasks(limit=50, cursor=None, status=None)
    assert tasks == ()
    assert worker.enqueued == []


async def test_batch_view_exposes_target_results_for_multi_target_children():
    svc, store, _worker = await service()
    receipt = await svc.submit_multi_target(
        source_type="openlist_path",
        source_path="/movie.mkv",
        provider="openlist",
        source_identity="openlist:path:movie",
        targets=[("115_normal", "0"), ("115_open", "123")],
        options=RapidOptions(),
    )

    view = await svc.get_batch(receipt.batch_id)

    assert view.expansion_status == "completed"
    assert view.target_results is not None
    assert set(view.target_results) == {"115_normal:0", "115_open:123"}
    assert view.target_results["115_normal:0"].target_type == "115_normal"
    assert view.target_results["115_open:123"].target_cid == "123"
    assert view.target_results["115_open:123"].task_id is not None


async def test_confirm_task_oversize_resumes_with_skip_confirm_gate():
    svc, store, worker = await service()
    receipt = await svc.submit_share(raw_url="https://115.com/s/swn123", password=None, target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(
        receipt.task_id,
        TransferTaskPatch(status=TaskStatus.AWAITING_CONFIRMATION, pending_reason="oversize", pending_name="big.mkv", total_bytes=999),
    )
    worker.enqueued.clear()

    resumed = await svc.confirm_task(receipt.task_id)

    assert resumed.status == "pending"
    record = await store.get_task(receipt.task_id)
    assert record.status is TaskStatus.PENDING
    assert record.skip_confirm_gate is True
    assert record.allow_upload_fallback is False
    assert record.pending_reason is None
    assert worker.enqueued == [receipt.task_id]


async def test_confirm_task_upload_fallback_resumes_with_upload_fallback_confirmed():
    svc, store, worker = await service()
    receipt = await svc.submit_share(raw_url="https://115.com/s/swn123", password=None, target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(
        receipt.task_id,
        TransferTaskPatch(status=TaskStatus.AWAITING_CONFIRMATION, pending_reason="upload_fallback", pending_name="big.mkv", total_bytes=999),
    )

    await svc.confirm_task(receipt.task_id)

    record = await store.get_task(receipt.task_id)
    assert record.status is TaskStatus.PENDING
    assert record.upload_fallback_confirmed is True
    assert record.skip_confirm_gate is False
    assert record.pending_reason is None


async def test_confirm_task_openlist_move_sets_only_move_confirmation():
    svc, store, worker = await service()
    now = datetime.now(UTC)
    await store.upsert_temp_resource(
        TemporaryResourceRecord(
            resource_id="quark-saved:task",
            resource_type="provider_saved_share",
            provider="quark_share",
            mount_path="/夸克网盘/SubNotifyHub-Rapid-task",
            file_id="folder-1",
            source_identity="quark-share:source",
            expires_at=now + timedelta(hours=1),
            cleanup_status="pending",
        )
    )
    receipt = await svc.submit_owned_openlist_path(
        path="/夸克网盘/SubNotifyHub-Rapid-task/Movie.mkv",
        target_cid="0",
        target_type="115_normal",
        options=RapidOptions(allow_upload_fallback=True),
        owned_temp_resource_id="quark-saved:task",
    )
    await store.update_task(
        receipt.task_id,
        TransferTaskPatch(
            status=TaskStatus.AWAITING_CONFIRMATION,
            pending_reason="openlist_move",
            pending_name="Movie.mkv",
            total_bytes=2_111_126_885,
        ),
    )

    await svc.confirm_task(receipt.task_id)

    record = await store.get_task(receipt.task_id)
    assert record.status is TaskStatus.PENDING
    assert record.openlist_move_confirmed is True
    assert record.upload_fallback_confirmed is False
    assert record.skip_confirm_gate is False
    assert worker.enqueued == [receipt.task_id, receipt.task_id]


async def test_confirm_task_rejects_non_awaiting_task():
    svc, store, worker = await service()
    receipt = await svc.submit_share(raw_url="https://115.com/s/swn123", password=None, target_cid="0", target_type="115_normal", options=RapidOptions())

    with pytest.raises(NetdiskRapidError) as exc:
        await svc.confirm_task(receipt.task_id)

    assert exc.value.code == "TASK_NOT_AWAITING_CONFIRMATION"


async def test_cancel_task_from_awaiting_confirmation_marks_cancelled_and_clears_pending():
    svc, store, worker = await service()
    receipt = await svc.submit_share(raw_url="https://115.com/s/swn123", password=None, target_cid="0", target_type="115_normal", options=RapidOptions())
    await store.update_task(
        receipt.task_id,
        TransferTaskPatch(status=TaskStatus.AWAITING_CONFIRMATION, pending_reason="oversize", pending_name="big.mkv", total_bytes=999),
    )

    view = await svc.cancel_task(receipt.task_id)

    assert view.status == "cancelled"
    record = await store.get_task(receipt.task_id)
    assert record.pending_reason is None
    assert receipt.task_id in worker.cancelled
