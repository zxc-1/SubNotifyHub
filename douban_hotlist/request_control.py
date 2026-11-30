"""Loop-local request capacity, cooldown and cancellable subject sharing."""

from __future__ import annotations

import asyncio
import math
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Awaitable, Callable, TypeVar
from urllib.parse import urlsplit

from core.loop_local import loop_local
from settings.runtime import get_settings

T = TypeVar("T")


class DoubanFetchError(RuntimeError):
    def __init__(self, reason: str, retry_after: float | None = None):
        self.reason = reason
        self.retry_after = retry_after
        super().__init__(reason)


def parse_retry_after(value: str | None, *, wall_clock: Callable[[], float] = time.time) -> float:
    try:
        seconds = float(str(value))
    except (TypeError, ValueError):
        try:
            seconds = parsedate_to_datetime(str(value)).timestamp() - wall_clock()
        except (TypeError, ValueError, OverflowError):
            return 300.0
    return max(1.0, min(3600.0, seconds)) if math.isfinite(seconds) else 300.0


def _host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return "douban.com" if host == "douban.com" or host.endswith(".douban.com") else host


@dataclass
class _HostState:
    semaphore: asyncio.Semaphore
    until: float = 0
    reason: str = ""


class RequestControl:
    def __init__(self, *, limit: int = 3, clock: Callable[[], float] = time.monotonic):
        self.limit = limit if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0 else 3
        self.clock = clock
        self.hosts: dict[str, _HostState] = {}
        self.inflight: dict[str, asyncio.Task] = {}

    def _state(self, url: str) -> _HostState:
        return self.hosts.setdefault(_host(url), _HostState(asyncio.Semaphore(self.limit)))

    def _check(self, state: _HostState) -> None:
        remaining = state.until - self.clock()
        if remaining > 0:
            raise DoubanFetchError(state.reason, remaining)

    @asynccontextmanager
    async def permit(self, url: str):
        state = self._state(url)
        self._check(state)
        async with state.semaphore:
            self._check(state)
            yield

    def reject(self, url: str, reason: str, retry_after: float) -> None:
        state = self._state(url)
        until = self.clock() + retry_after
        if until >= state.until:
            state.until, state.reason = until, reason

    async def singleflight(self, key: str, producer: Callable[[], Awaitable[T]]) -> T:
        task = self.inflight.get(key)
        if task is None:
            task = asyncio.create_task(producer())
            self.inflight[key] = task

            def finished(done: asyncio.Task) -> None:
                if self.inflight.get(key) is done:
                    self.inflight.pop(key, None)
                if not done.cancelled():
                    done.exception()

            task.add_done_callback(finished)
        return await asyncio.shield(task)


def get_request_control() -> RequestControl:
    def create() -> RequestControl:
        configured = getattr(get_settings(), "HOTLIST_META_CONCURRENCY", 3)
        return RequestControl(limit=configured)

    return loop_local("douban_hotlist.request_control", create)
