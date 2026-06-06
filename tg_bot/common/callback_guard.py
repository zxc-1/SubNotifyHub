"""Idempotency guard for callback handlers.

Users can click inline buttons repeatedly and Telegram may deliver callbacks
concurrently. For commit/submit actions, this may cause double submits.

This module provides a per-key async lock with a simple TTL cleanup.
"""

from __future__ import annotations

import asyncio
import time
import weakref
from contextlib import asynccontextmanager
from typing import AsyncIterator, Dict, Tuple

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


class CallbackGuard:
    def __init__(self) -> None:
        # Keep loop-bound locks per event loop.
        # key: loop -> { 'mu': asyncio.Lock, 'locks': {key: (lock, exp)} }
        self._by_loop: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Dict[str, object]]" = weakref.WeakKeyDictionary()

    def _state(self) -> Dict[str, object]:
        loop = asyncio.get_running_loop()
        st = self._by_loop.get(loop)
        if st is None:
            st = {"mu": asyncio.Lock(), "locks": {}}
            self._by_loop[loop] = st
        return st

    def _now(self) -> float:
        return time.time()

    def _cleanup_locked(self, locks: Dict[str, Tuple[asyncio.Lock, float]], now: float) -> None:
        """Remove expired (and unlocked) entries from a loop-local lock map."""
        for k, (lk, exp) in list(locks.items()):
            if exp <= now and (not lk.locked()):
                locks.pop(k, None)

    @asynccontextmanager
    async def guard(self, key: str, *, ttl_sec: float = 90.0) -> AsyncIterator[bool]:
        """Try to acquire guard for `key`.

        Usage:
            async with CALLBACK_GUARD.guard(key) as ok:
                if not ok: ...
                ... do work ...
        """
        k = str(key or "").strip()
        if not k:
            yield True
            return

        now = self._now()
        st = self._state()
        mu: asyncio.Lock = st["mu"]  # type: ignore[assignment]
        locks: Dict[str, Tuple[asyncio.Lock, float]] = st["locks"]  # type: ignore[assignment]

        duplicate = False
        async with mu:
            # remove expired entries that are not locked
            for kk, (lk0, exp0) in list(locks.items()):
                if exp0 <= now and (not lk0.locked()):
                    locks.pop(kk, None)

            lk, exp = locks.get(k, (asyncio.Lock(), 0.0))
            # If first time, record it
            if k not in locks:
                locks[k] = (lk, now + float(ttl_sec))
            # Already running
            if lk.locked():
                duplicate = True
            # Acquire immediately under mutex to avoid race
            if not duplicate:
                await lk.acquire()
                locks[k] = (lk, now + float(ttl_sec))

        if duplicate:
            yield False
            return

        try:
            yield True
        finally:
            try:
                lk.release()
            except Exception as e:
                biz.warn_once("⚠️ 操作异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
                pass


CALLBACK_GUARD = CallbackGuard()
