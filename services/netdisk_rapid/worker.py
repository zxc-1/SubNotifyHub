from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.sanitization import redact_sensitive_text


@dataclass(frozen=True)
class WorkerTaskContext:
    task_id: str
    cancel_requested: Callable[[], bool]
    progress: Callable[[int, int | None], Awaitable[None]] | Callable[[int, int | None], None] | None = None


class NetdiskRapidWorker:
    def __init__(self, *, usecase: Any | None = None) -> None:
        self.usecase = usecase
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._runner: asyncio.Task | None = None
        self._accepting = True
        self._cancel_requested: set[str] = set()
        self.last_errors: dict[str, str] = {}

    @property
    def accepting(self) -> bool:
        return self._accepting

    async def start(self) -> None:
        if self._runner is None or self._runner.done():
            self._accepting = True
            self._runner = asyncio.create_task(self._run(), name="netdisk-rapid-worker")

    async def enqueue_task(self, task_id: str) -> None:
        if not self._accepting:
            raise RuntimeError("netdisk rapid worker is not accepting tasks")
        await self.start()
        await self._queue.put(task_id)

    def request_cancel(self, task_id: str) -> None:
        self._cancel_requested.add(task_id)

    def clear_cancel(self, task_id: str) -> None:
        self._cancel_requested.discard(task_id)

    def is_cancel_requested(self, task_id: str) -> bool:
        return task_id in self._cancel_requested

    async def join(self) -> None:
        await self._queue.join()

    async def stop_accepting(self) -> None:
        self._accepting = False

    async def drain_or_cancel(self, *, timeout: float = 5.0) -> None:
        self._accepting = False
        if self._runner is None:
            return
        try:
            await asyncio.wait_for(self._queue.join(), timeout=timeout)
        except asyncio.TimeoutError:
            self._runner.cancel()
            await asyncio.gather(self._runner, return_exceptions=True)
        if self._queue.empty():
            self._runner.cancel()
            await asyncio.gather(self._runner, return_exceptions=True)

    async def _run(self) -> None:
        while True:
            task_id = await self._queue.get()
            try:
                await self._process(task_id)
            finally:
                self._queue.task_done()

    async def _process(self, task_id: str) -> None:
        if self.usecase is None:
            return
        run_task = getattr(self.usecase, "run_task", None)
        if callable(run_task):
            context = WorkerTaskContext(task_id=task_id, cancel_requested=lambda: task_id in self._cancel_requested)
            try:
                await maybe_await(run_task(task_id, context))
            except Exception as exc:
                self.last_errors[task_id] = redact_sensitive_text(exc)
            finally:
                # 任务进终态后清理取消标记，避免 _cancel_requested 随长运行单调增长。
                self._cancel_requested.discard(task_id)
