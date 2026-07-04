"""Idempotency guard for callback handlers.

Users can click inline buttons repeatedly and Telegram may deliver callbacks
concurrently. For commit/submit actions, this may cause double submits.

This module provides a per-key async lock with a simple TTL cleanup.

M5 部署边界（重要）：本 guard 仅在单进程内有效（内存 per-event-loop 锁）。
当前部署为 Docker 单容器（见 CLAUDE.md），单进程前提成立，够用。
若未来横向扩容到多副本/多进程，此 guard 不再能防跨进程双提交，需改为
基于 sqlite（或外部存储）的幂等表；同时 callback token（callback_codec）
也应绑定 owner(chat_id,user_id) 并支持一次性消费，作为纵深防御。
"""

from __future__ import annotations

import asyncio
import time
import weakref
from contextlib import asynccontextmanager
from typing import AsyncIterator, Dict, Tuple

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

_WARN_GENERIC = "⚠️ 操作异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。"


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
                biz.warn_once(_WARN_GENERIC, key="callback_guard:lock_release_failed", exc=e)
                pass


CALLBACK_GUARD = CallbackGuard()
