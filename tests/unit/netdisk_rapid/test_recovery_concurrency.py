from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from services.netdisk_rapid.models import MaterialMode, SourceStage, TaskStatus, TransferMode, TransferTaskPatch, TransferTaskRecord
from services.netdisk_rapid.task_service import NetdiskRapidTaskService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


def record(task_id, status):
    now = datetime.now(UTC)
    return TransferTaskRecord(
        task_id,
        "provider_share_entry",
        "123_share",
        "synthetic",
        "/entry",
        "115_normal",
        "0",
        TransferMode.REJECT,
        MaterialMode.REJECT,
        SourceStage.NATIVE,
        status,
        now,
        now,
        route_mode="native_only",
    )


async def test_stale_recovery_snapshot_does_not_fail_a_concurrent_retry():
    snapshot_read = asyncio.Event()
    release = asyncio.Event()

    class SnapshotStore(AsyncInMemoryNetdiskRapidStore):
        async def list_tasks(self, **kwargs):
            result = await super().list_tasks(**kwargs)
            snapshot_read.set()
            await release.wait()
            return result

    store = SnapshotStore()
    await store.create_task(record("task", TaskStatus.HASHING))
    queued = []

    async def enqueue(task_id):
        queued.append(task_id)

    service = NetdiskRapidTaskService(store=store, worker=SimpleNamespace(enqueue_task=enqueue))
    service.native_only = True
    restoring = asyncio.create_task(service.resume_pending_and_interrupted())
    try:
        await asyncio.wait_for(snapshot_read.wait(), timeout=1)
        await store.update_task("task", TransferTaskPatch(status=TaskStatus.FAILED))
        await service.retry_task("task")
        release.set()
        await restoring
        current = await store.get_task("task")
        assert current.status is TaskStatus.PENDING
        assert current.run_no == 2
        assert current.error_code is None
        assert queued == ["task"]
    finally:
        release.set()
        await asyncio.gather(restoring, return_exceptions=True)


async def test_background_recovery_does_not_restart_a_live_worker_run():
    from services.netdisk_rapid.worker import NetdiskRapidWorker

    store = AsyncInMemoryNetdiskRapidStore()
    await store.create_task(record("active", TaskStatus.PENDING))
    entered = asyncio.Event()
    release = asyncio.Event()
    runs = []

    class Usecase:
        async def run_task(self, task_id, _context):
            current = await store.get_task(task_id)
            runs.append(current.run_no)
            await store.update_task(task_id, TransferTaskPatch(status=TaskStatus.HASHING))
            entered.set()
            await release.wait()
            await store.update_task(task_id, TransferTaskPatch(status=TaskStatus.SUCCESS))

    worker = NetdiskRapidWorker(usecase=Usecase(), store=store)
    service = NetdiskRapidTaskService(store=store, worker=worker)
    service.native_only = True
    try:
        await worker.enqueue_task("active")
        await asyncio.wait_for(entered.wait(), timeout=1)
        assert await service.resume_pending_and_interrupted() == ()
        assert (await store.get_task("active")).run_no == 1
        release.set()
        await asyncio.wait_for(worker.join(), timeout=1)
        assert runs == [1]
    finally:
        release.set()
        await worker.drain_or_cancel(timeout=1)


async def test_paginated_recovery_excludes_tasks_created_after_it_started():
    store = AsyncInMemoryNetdiskRapidStore()
    first = record("first", TaskStatus.PENDING)
    await store.create_task(first)
    entered = asyncio.Event()
    release = asyncio.Event()
    queued = []

    async def enqueue(task_id):
        queued.append(task_id)
        if task_id == "first":
            entered.set()
            await release.wait()

    # Force a second page without replacing the actual query/filter logic.
    original_list = store.list_tasks

    async def single_page(**kwargs):
        return await original_list(**{**kwargs, "limit": 1})

    store.list_tasks = single_page
    await store.create_task(replace(first, task_id="second"))
    service = NetdiskRapidTaskService(store=store, worker=SimpleNamespace(enqueue_task=enqueue))
    service.native_only = True
    restoring = asyncio.create_task(service.resume_pending_and_interrupted())
    try:
        await asyncio.wait_for(entered.wait(), timeout=1)
        await store.create_task(record("new-live-task", TaskStatus.HASHING))
        release.set()
        await restoring
        assert queued == ["first", "second"]
        assert (await store.get_task("new-live-task")).status is TaskStatus.HASHING
        assert (await store.get_task("new-live-task")).run_no == 1
    finally:
        release.set()
        await asyncio.gather(restoring, return_exceptions=True)
