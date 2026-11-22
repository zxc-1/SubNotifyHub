from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from services.netdisk_connections.task_secrets import TaskSecretService
from services.netdisk_rapid.batch_coordinator import BatchExpansionWorker
from services.netdisk_rapid.credentials import RapidCredentialStore
from services.netdisk_rapid.models import BatchStatus, BatchTaskPatch, TaskStatus, TransferTaskPatch
from services.netdisk_rapid.options import RapidBatchOptions
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.runtime_factory import _NativeRouteResolver
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore
from services.netdisk_rapid.worker import NetdiskRapidWorker

pytestmark = pytest.mark.asyncio


def make_service(store, *, worker=None, batch_worker=None):
    credentials = RapidCredentialStore(store)
    service = NetdiskRapidTaskService(
        store=store,
        worker=worker,
        batch_worker=batch_worker,
        route_resolver=_NativeRouteResolver(credentials),
        task_secret_service=TaskSecretService(store=credentials),
    )
    service.native_only = True
    return service, credentials


async def submit(service, kind, password):
    params = dict(
        provider_id="pan123",
        source_share_id="synthetic-share",
        source_entry_ref="entry",
        source_entry_path="/entry",
        password=password,
        target_cid="0",
        target_type="115_normal",
    )
    if kind == "task":
        return await service.submit_native_entry(**params)
    return await service.submit_native_directory(**params, options=RapidBatchOptions())


async def only_record(store, kind):
    lister = store.list_tasks if kind == "task" else store.list_batches
    rows, cursor = await lister(limit=10, cursor=None, status=None)
    assert len(rows) == 1 and cursor is None
    return rows[0]


@pytest.mark.parametrize("persistent", [False, True])
@pytest.mark.parametrize("kind", ["task", "batch"])
@pytest.mark.parametrize("password", [None, "synthetic-password"])
async def test_rejected_submission_is_failed_and_not_resumed(tmp_path, persistent, kind, password):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    worker = NetdiskRapidWorker()
    batch_worker = BatchExpansionWorker(coordinator=SimpleNamespace())
    await worker.stop_accepting()
    await batch_worker.stop_accepting()
    service, credentials = make_service(store, worker=worker, batch_worker=batch_worker)

    with pytest.raises(RuntimeError, match="not accepting"):
        await submit(service, kind, password)

    if persistent:
        store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    record = await only_record(store, kind)
    assert record.status.value == "failed"
    assert record.error_code == f"{kind.upper()}_SUBMIT_FAILED"
    assert record.source_secret_ref is None
    owner_id = record.task_id if kind == "task" else record.batch_id
    assert await credentials.get_task_secret_by_owner(owner_type=kind, owner_id=owner_id, provider_id="pan123") is None
    service, _ = make_service(store, worker=worker, batch_worker=batch_worker)
    assert await service.resume_pending_and_interrupted() == ()


@pytest.mark.parametrize("persistent", [False, True])
@pytest.mark.parametrize("kind", ["task", "batch"])
async def test_cancellation_during_enqueue_compensates_submission(tmp_path, persistent, kind):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    started = asyncio.Event()

    async def blocked_enqueue(_owner_id):
        started.set()
        await asyncio.Event().wait()

    queue = SimpleNamespace(enqueue_task=blocked_enqueue, enqueue_batch=blocked_enqueue)
    service, credentials = make_service(store, worker=queue, batch_worker=queue)
    pending = asyncio.create_task(submit(service, kind, "synthetic-password"))
    await asyncio.wait_for(started.wait(), timeout=2)
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending

    record = await only_record(store, kind)
    assert record.status.value == "failed"
    assert record.source_secret_ref is None
    owner_id = record.task_id if kind == "task" else record.batch_id
    assert await credentials.get_task_secret_by_owner(owner_type=kind, owner_id=owner_id, provider_id="pan123") is None


@pytest.mark.parametrize("persistent", [False, True])
@pytest.mark.parametrize("kind", ["task", "batch"])
async def test_old_submission_failure_does_not_overwrite_newer_run_or_delete_its_secret(tmp_path, persistent, kind):
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()

    async def enqueue_with_newer_run(owner_id):
        if kind == "task":
            await store.update_task(owner_id, TransferTaskPatch(status=TaskStatus.PENDING, increment_run_no=True))
        else:
            await store.update_batch(owner_id, BatchTaskPatch(status=BatchStatus.RUNNING, increment_run_no=True))
        raise RuntimeError("old submission failed")

    queue = SimpleNamespace(enqueue_task=enqueue_with_newer_run, enqueue_batch=enqueue_with_newer_run)
    service, credentials = make_service(store, worker=queue, batch_worker=queue)
    with pytest.raises(RuntimeError, match="old submission failed"):
        await submit(service, kind, "synthetic-password")

    record = await only_record(store, kind)
    assert record.run_no == 2
    assert record.status.value == ("pending" if kind == "task" else "running")
    assert record.error_code is None
    owner_id = record.task_id if kind == "task" else record.batch_id
    secret = await credentials.get_task_secret_by_owner(owner_type=kind, owner_id=owner_id, provider_id="pan123")
    assert secret is not None and secret.secret_ref == record.source_secret_ref


@pytest.mark.parametrize("kind", ["task", "batch"])
async def test_ordinary_update_cannot_restore_reference_removed_by_submission_cas(tmp_path, kind):
    from contextlib import asynccontextmanager

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    service, credentials = make_service(store)
    await submit(service, kind, "synthetic-password")
    record = await only_record(store, kind)
    owner_id = record.task_id if kind == "task" else record.batch_id
    paused = asyncio.Event()
    resume = asyncio.Event()
    writer = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    original_connection = writer._connection
    connections = 0

    @asynccontextmanager
    async def delayed_connection():
        nonlocal connections
        connections += 1
        if connections == 2:
            paused.set()
            await resume.wait()
        async with original_connection() as conn:
            yield conn

    writer._connection = delayed_connection
    updater = writer.update_task if kind == "task" else writer.update_batch
    patch = TransferTaskPatch(increment_run_no=True) if kind == "task" else BatchTaskPatch(increment_run_no=True)
    updating = asyncio.create_task(updater(owner_id, patch))
    try:
        await asyncio.wait_for(paused.wait(), timeout=2)
        await service._compensate_native_submission(
            owner_type=kind, owner_id=owner_id, record=record, secret_ref=record.source_secret_ref, original_error=RuntimeError("synthetic refusal")
        )
        resume.set()
        await updating
        latest = await only_record(store, kind)
        assert latest.status.value == "failed"
        assert latest.source_secret_ref is None
        assert latest.run_no == 2
        assert await credentials.get_task_secret_by_owner(owner_type=kind, owner_id=owner_id, provider_id="pan123") is None
    finally:
        resume.set()
        await asyncio.gather(updating, return_exceptions=True)
