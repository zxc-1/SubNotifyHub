"""Async and POSIX advisory guards for shared-data coordination.

All cooperating workers must use the same mounted data root. This does not
provide remote-service exactly-once semantics.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import weakref
from contextlib import asynccontextmanager
from pathlib import Path

from core.data_paths import resolve_file_with_data_fallback
from core.loop_local import loop_local

from .mediahelp_instance import mediahelp_instance_key, mediahelp_target
from .subscription_identity import SubscriptionStateUnavailable, subscription_identity


def coordination_root() -> Path:
    return resolve_file_with_data_fallback(
        "/data/forward_bridge/subscription_coordination",
        fallback_name="forward_bridge/subscription_coordination",
        is_dir=True,
    )[0]


async def _acquire_file(fd: int, deadline: float) -> None:
    import fcntl

    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if asyncio.get_running_loop().time() >= deadline:
                raise SubscriptionStateUnavailable("lock_unavailable: coordination timed out") from None
            await asyncio.sleep(0.02)


@asynccontextmanager
async def coordination_guard(namespace: str, key: str, *, root: Path | None = None, timeout: float = 15):
    """Serialize a deterministic namespace/key without blocking the event loop."""
    path = root if root is not None else coordination_root()
    digest = hashlib.sha256(f"{namespace}:{key}".encode()).hexdigest()
    lock_path = path / f"{digest}.lock"
    locks = loop_local("forward_bridge:coordination_locks", weakref.WeakValueDictionary)
    local_lock = locks.setdefault(str(lock_path), asyncio.Lock())
    fd = None
    acquired = False
    deadline = asyncio.get_running_loop().time() + timeout
    try:
        try:
            await asyncio.wait_for(local_lock.acquire(), timeout=max(0.001, timeout))
            acquired = True
            path.mkdir(parents=True, exist_ok=True)
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
            await _acquire_file(fd, deadline)
        except (OSError, ImportError, asyncio.TimeoutError) as exc:
            raise SubscriptionStateUnavailable(f"lock_unavailable: {type(exc).__name__}") from exc
        yield
    finally:
        if fd is not None:
            os.close(fd)  # Closing releases flock, including on cancellation.
        if acquired:
            local_lock.release()


@asynccontextmanager
async def subscription_guard(media_type: str, tmdb_id: int):
    kind, number = subscription_identity(media_type, tmdb_id)
    with mediahelp_target():
        async with coordination_guard("subscription", f"{mediahelp_instance_key()}:{kind}-{number}"):
            yield
