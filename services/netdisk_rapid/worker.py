from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.sanitization import redact_sensitive_text


@dataclass(frozen=True)
class WorkerTaskContext:
    task_id: str
    cancel_requested: Callable[[], bool]
    progress: Callable[[int, int | None], Awaitable[None]] | Callable[[int, int | None], None] | None = None


@dataclass(frozen=True)
class _QueuedTask:
    task_id: str
    batch_id: str | None
    batch_limit: int
    run_no: int


class NetdiskRapidWorker:
    def __init__(self, *, usecase: Any | None = None, store: Any | None = None, max_concurrency: int = 2, queue_maxsize: int = 100) -> None:
        self.usecase = usecase
        self.store = store if store is not None else getattr(usecase, "store", None)
        self.max_concurrency = _concurrency(max_concurrency)
        self.queue_maxsize = max(1, int(queue_maxsize))
        self._pending: deque[_QueuedTask] = deque()
        self._known_runs: set[tuple[str, int]] = set()
        self._active: dict[str, asyncio.Task] = {}
        self._batch_active: dict[str, int] = {}
        self._changed = asyncio.Condition()
        self._idle = asyncio.Event()
        self._idle.set()
        self._recovery: asyncio.Task | None = None
        self._drain_lock = asyncio.Lock()
        self._runner: asyncio.Task | None = None
        self._accepting = True
        self._cancel_requested: set[str] = set()
        self.last_errors: dict[str, str] = {}

    @property
    def accepting(self) -> bool:
        return self._accepting

    async def start(self) -> None:
        async with self._changed:
            if self._runner is None or self._runner.done():
                self._accepting = True
                self._runner = asyncio.create_task(self._run(), name="netdisk-rapid-worker")

    async def enqueue_task(self, task_id: str) -> None:
        if not self._accepting:
            raise RuntimeError("netdisk rapid worker is not accepting tasks")
        await self.start()
        queued = await self._queued_task(task_id)
        identity = (task_id, queued.run_no)
        async with self._changed:
            await self._changed.wait_for(lambda: not self._accepting or identity in self._known_runs or len(self._pending) < self.queue_maxsize)
            if not self._accepting:
                raise RuntimeError("netdisk rapid worker is not accepting tasks")
            if identity in self._known_runs:
                return
            self._pending.append(queued)
            self._known_runs.add(identity)
            self._idle.clear()
            self._changed.notify_all()

    async def _queued_task(self, task_id: str) -> _QueuedTask:
        record = await self.store.get_task(task_id) if self.store is not None else None
        batch_id = getattr(record, "batch_id", None)
        batch = await self.store.get_batch(batch_id) if batch_id else None
        limit = _concurrency(getattr(batch, "concurrency", self.max_concurrency))
        return _QueuedTask(task_id, batch_id, min(limit, self.max_concurrency), getattr(record, "run_no", 1))

    def request_cancel(self, task_id: str) -> None:
        self._cancel_requested.add(task_id)

    def clear_cancel(self, task_id: str) -> None:
        self._cancel_requested.discard(task_id)

    def is_cancel_requested(self, task_id: str) -> bool:
        return task_id in self._cancel_requested

    def owns_run(self, task_id: str, run_no: int) -> bool:
        return (task_id, run_no) in self._known_runs

    async def join(self) -> None:
        if self._recovery is not None:
            await asyncio.shield(self._recovery)
        await self._idle.wait()

    def track_recovery(self, recovery: asyncio.Task) -> None:
        self._recovery = recovery

    async def stop_accepting(self) -> None:
        async with self._changed:
            self._accepting = False
            self._changed.notify_all()

    async def drain_or_cancel(self, *, timeout: float = 5.0) -> None:
        async with self._drain_lock:
            await self.stop_accepting()
            try:
                await asyncio.wait_for(self._idle.wait(), timeout=timeout)
            except TimeoutError:
                pass
            finally:
                if self._runner is not None:
                    self._runner.cancel()
                    await asyncio.gather(self._runner, return_exceptions=True)
                running = tuple(self._active.values())
                for task in running:
                    task.cancel()
                await asyncio.gather(*running, return_exceptions=True)
                async with self._changed:
                    for queued in self._pending:
                        self._cancel_requested.discard(queued.task_id)
                    self._pending.clear()
                    self._known_runs.clear()
                    self._recovery = None
                    self._idle.set()
                    self._changed.notify_all()

    def _next_ready(self) -> _QueuedTask | None:
        if len(self._active) >= self.max_concurrency:
            return None
        return next(
            (
                queued
                for queued in self._pending
                if queued.task_id not in self._active and (queued.batch_id is None or self._batch_active.get(queued.batch_id, 0) < queued.batch_limit)
            ),
            None,
        )

    async def _run(self) -> None:
        while True:
            async with self._changed:
                await self._changed.wait_for(lambda: self._next_ready() is not None)
                queued = self._next_ready()
                assert queued is not None
                self._pending.remove(queued)
                if queued.batch_id is not None:
                    self._batch_active[queued.batch_id] = self._batch_active.get(queued.batch_id, 0) + 1
                self._active[queued.task_id] = asyncio.create_task(self._execute(queued), name=f"netdisk-rapid:{queued.task_id}")
                self._changed.notify_all()

    async def _execute(self, queued: _QueuedTask) -> None:
        try:
            await self._process(queued.task_id)
        finally:
            async with self._changed:
                self._active.pop(queued.task_id, None)
                self._known_runs.discard((queued.task_id, queued.run_no))
                if not any(task_id == queued.task_id for task_id, _run_no in self._known_runs):
                    self._cancel_requested.discard(queued.task_id)
                if queued.batch_id is not None:
                    count = self._batch_active[queued.batch_id] - 1
                    if count:
                        self._batch_active[queued.batch_id] = count
                    else:
                        self._batch_active.pop(queued.batch_id)
                if not self._pending and not self._active:
                    self._idle.set()
                self._changed.notify_all()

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


def _concurrency(value: object) -> int:
    return min(8, max(1, value)) if type(value) is int else 2
