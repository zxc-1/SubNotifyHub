from __future__ import annotations

import asyncio

import pytest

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
