from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Dict, Tuple

from core.loop_local import loop_local
from core.suppress import suppress


@dataclass
class _State:
    mu: asyncio.Lock
    locks: Dict[str, Tuple[asyncio.Lock, float]]  # key -> (lock, exp_monotonic)


class SingleFlightGuard:
    """A non-blocking single-flight guard.

    - If a key is already running, guard() yields ok=False immediately.
    - If not running, it acquires the lock and yields ok=True.
    - TTL is used to clean up forgotten keys (best-effort safety).
    """

    def _state(self) -> _State:
        st = loop_local(
            "singleflight:state",
            lambda: _State(mu=asyncio.Lock(), locks={}),
        )
        return st

    def _cleanup_locked(self, locks: Dict[str, Tuple[asyncio.Lock, float]], now: float) -> None:
        # Best-effort cleanup: drop expired entries only when they are not locked.
        try:
            dead = [k for k, (lk, exp) in list(locks.items()) if (float(exp) < float(now)) and (not lk.locked())]
            for k in dead:
                locks.pop(k, None)
        except Exception:
            return

    @asynccontextmanager
    async def guard(self, key: str, *, ttl_sec: float = 600.0):
        k = str(key or "").strip()
        if not k:
            # Degenerate: allow through.
            yield True
            return

        st = self._state()
        lk: asyncio.Lock
        duplicate = False

        # Acquire global mutex to safely check/create the per-key lock.
        async with st.mu:
            now = time.monotonic()
            self._cleanup_locked(st.locks, now)
            lk, exp = st.locks.get(k, (asyncio.Lock(), 0.0))

            # If someone is already holding the lock, return ok=False quickly.
            if lk.locked():
                duplicate = True

            # Ensure the lock object is stored.
            if not duplicate:
                st.locks[k] = (lk, float(now) + float(ttl_sec))

            # Acquire while still under mu to avoid races.
            # This should be immediate because we just checked !locked().
            if not duplicate:
                await lk.acquire()

        if duplicate:
            yield False
            return

        try:
            yield True
        finally:
            try:
                lk.release()
            except RuntimeError as exc:
                suppress(site="singleflight:release_lock", exc=exc, fallback=None)


SINGLEFLIGHT = SingleFlightGuard()
