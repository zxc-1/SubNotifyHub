from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_connections.task_secrets import ShareAccessSecret, TaskSecretService
from services.netdisk_rapid.credentials import RapidCredentialStore
from services.netdisk_rapid.models import MaterialMode, SourceStage, TaskStatus, TemporaryResourceRecord, TransferMode, TransferTaskRecord
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class Queue:
    def __init__(self):
        self.tasks = []
        self.cancelled = set()

    async def enqueue_task(self, task_id):
        self.tasks.append(task_id)

    def request_cancel(self, task_id):
        self.cancelled.add(task_id)

    def clear_cancel(self, task_id):
        self.cancelled.discard(task_id)

    def is_cancel_requested(self, task_id):
        return task_id in self.cancelled


@pytest.mark.parametrize("persistent", [False, True])
async def test_concurrent_retry_cannot_overwrite_winning_secret_or_task(tmp_path, persistent):
    if persistent:
        stores = (PersistentNetdiskRapidStore(tmp_path / "runtime.db"), PersistentNetdiskRapidStore(tmp_path / "runtime.db"))
    else:
        store = AsyncInMemoryNetdiskRapidStore()
        stores = (store, store)
    credentials = tuple(RapidCredentialStore(store) for store in stores)
    secrets = tuple(TaskSecretService(store=credential) for credential in credentials)
    queue = Queue()
    services = tuple(NetdiskRapidTaskService(store=store, worker=queue, task_secret_service=secret) for store, secret in zip(stores, secrets, strict=True))
    for service in services:
        service.native_only = True
    now = datetime.now(UTC)
    old_ref = await secrets[0].put(
        owner_type="task", owner_id="task", provider_id="pan123", secret=ShareAccessSecret("old"), expires_at=now + timedelta(hours=1)
    )
    await stores[0].create_task(
        TransferTaskRecord(
            "task",
            "provider_share_entry",
            "123_share",
            "original",
            "/original.bin",
            "115_normal",
            "100",
            TransferMode.REJECT,
            MaterialMode.STRICT_RAPID,
            SourceStage.NATIVE,
            TaskStatus.FAILED,
            now,
            now,
            route_mode="native_only",
            source_secret_ref=old_ref,
            source_password_required=True,
        )
    )
    started, release = asyncio.Event(), asyncio.Event()
    method_name = "compare_and_update_task" if hasattr(stores[0], "compare_and_update_task") else "update_task"
    commit = getattr(stores[0], method_name)

    async def delayed_commit(*args, **kwargs):
        if asyncio.current_task().get_name() == "first-retry":
            started.set()
            await release.wait()
        return await commit(*args, **kwargs)

    setattr(stores[0], method_name, delayed_commit)
    first = asyncio.create_task(services[0].retry_task("task", password="first"), name="first-retry")
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        receipt = await services[1].retry_task("task", password="winner")
        winning = await stores[1].get_task("task")
        assert receipt.task_id == "task" and winning.status is TaskStatus.PENDING
        release.set()
        outcome = (await asyncio.gather(first, return_exceptions=True))[0]
        assert isinstance(outcome, BaseException)
        current = await stores[1].get_task("task")
        assert current.source_secret_ref == winning.source_secret_ref
        assert current.status is TaskStatus.PENDING and current.run_no == winning.run_no == 2
        async with secrets[1].lease(secret_ref=current.source_secret_ref, owner_type="task", owner_id="task", provider_id="pan123") as material:
            assert material.password == "winner"
        assert queue.tasks == ["task"]
    finally:
        release.set()
        await asyncio.gather(first, return_exceptions=True)


async def test_retry_enqueue_failure_preserves_concurrent_cancellation():
    started, release = asyncio.Event(), asyncio.Event()

    class InterruptedQueue(Queue):
        async def enqueue_task(self, task_id):
            started.set()
            await release.wait()
            raise RuntimeError("synthetic enqueue failure")

    store = AsyncInMemoryNetdiskRapidStore()
    service = NetdiskRapidTaskService(store=store, worker=InterruptedQueue())
    service.native_only = True
    now = datetime.now(UTC)
    await store.create_task(
        TransferTaskRecord(
            "task",
            "provider_share_entry",
            "123_share",
            "original",
            "/original.bin",
            "115_normal",
            "100",
            TransferMode.REJECT,
            MaterialMode.STRICT_RAPID,
            SourceStage.NATIVE,
            TaskStatus.FAILED,
            now,
            now,
            route_mode="native_only",
        )
    )
    retry = asyncio.create_task(service.retry_task("task"))
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        assert (await service.cancel_task("task")).status == "cancelled"
        release.set()
        outcome = (await asyncio.gather(retry, return_exceptions=True))[0]
        assert isinstance(outcome, RuntimeError)
        current = await store.get_task("task")
        assert current.status is TaskStatus.CANCELLED
        assert all(attempt.phase != "retry_enqueue_failed" for attempt in await store.list_attempts("task"))
    finally:
        release.set()
        await asyncio.gather(retry, return_exceptions=True)


@pytest.mark.parametrize("persistent", [False, True])
async def test_losing_retry_preserves_winner_resource_owner_and_cancel_marker(tmp_path, persistent):
    if persistent:
        stores = (PersistentNetdiskRapidStore(tmp_path / "runtime.db"), PersistentNetdiskRapidStore(tmp_path / "runtime.db"))
    else:
        memory = AsyncInMemoryNetdiskRapidStore()
        stores = (memory, memory)
    store, queue = stores[0], Queue()
    services = tuple(NetdiskRapidTaskService(store=item, worker=queue) for item in stores)
    for service in services:
        service.native_only = True
    now = datetime.now(UTC)
    resource = await store.upsert_temp_resource(
        TemporaryResourceRecord("managed-copy", "provider_saved_share", "quark", None, "copy", "source", now + timedelta(hours=1), "pending")
    )
    await store.create_task(
        TransferTaskRecord(
            "task",
            "provider_share_entry",
            "quark_share",
            "original",
            "/original.bin",
            "115_normal",
            "100",
            TransferMode.REJECT,
            MaterialMode.STRICT_RAPID,
            SourceStage.NATIVE,
            TaskStatus.FAILED,
            now,
            now,
            route_mode="native_only",
            source_temp_resource_id=resource.resource_id,
            source_temp_resource_version=resource.lifecycle_version,
        )
    )
    queue.request_cancel("task")
    started, release = asyncio.Event(), asyncio.Event()
    commit = store.compare_and_update_task

    async def delayed_commit(*args, **kwargs):
        if asyncio.current_task().get_name() == "losing-retry":
            started.set()
            await release.wait()
        return await commit(*args, **kwargs)

    store.compare_and_update_task = delayed_commit
    loser = asyncio.create_task(services[0].retry_task("task"), name="losing-retry")
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        await services[1].retry_task("task")
        release.set()
        result = (await asyncio.gather(loser, return_exceptions=True))[0]
        assert isinstance(result, BaseException)
        assert queue.is_cancel_requested("task") is False
        assert await stores[1].has_active_temp_resource_owner(resource.resource_id, "task", datetime.now(UTC)) is True
        assert (await stores[1].get_task("task")).status is TaskStatus.PENDING
    finally:
        release.set()
        await asyncio.gather(loser, return_exceptions=True)


@pytest.mark.parametrize("persistent", [False, True])
async def test_managed_retry_enqueue_failure_releases_owner_and_preserves_error(tmp_path, persistent):
    class FailingQueue(Queue):
        async def enqueue_task(self, task_id):
            raise RuntimeError("synthetic enqueue failure")

    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db") if persistent else AsyncInMemoryNetdiskRapidStore()
    queue = FailingQueue()
    service = NetdiskRapidTaskService(store=store, worker=queue)
    service.native_only = True
    now = datetime.now(UTC)
    resource = await store.upsert_temp_resource(
        TemporaryResourceRecord("managed-copy", "provider_saved_share", "quark", None, "copy", "source", now + timedelta(hours=1), "pending")
    )
    await store.create_task(
        TransferTaskRecord(
            "task",
            "provider_share_entry",
            "quark_share",
            "original",
            "/original.bin",
            "115_normal",
            "100",
            TransferMode.REJECT,
            MaterialMode.STRICT_RAPID,
            SourceStage.NATIVE,
            TaskStatus.FAILED,
            now,
            now,
            route_mode="native_only",
            source_temp_resource_id=resource.resource_id,
            source_temp_resource_version=resource.lifecycle_version,
        )
    )
    with pytest.raises(RuntimeError, match="synthetic enqueue failure"):
        await service.retry_task("task")
    assert await store.has_active_temp_resource_owner(resource.resource_id, "task", datetime.now(UTC)) is False
    assert (await store.get_task("task")).error_code == "TASK_RETRY_ENQUEUE_FAILED"
