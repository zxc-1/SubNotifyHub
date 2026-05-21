from __future__ import annotations

import asyncio
from typing import Any


async def close_aiosqlite_connection(conn: Any, *, join_timeout: float = 1.0) -> None:
    """Close an aiosqlite connection and wait for its worker thread to exit.

    ``aiosqlite.Connection.close()`` drains the queue and stops the worker, but
    it does not join the underlying thread. Fast test/CI teardown can close the
    event loop while that worker is still reporting its final result, which
    surfaces as ``RuntimeError('Event loop is closed')`` in background threads.
    """
    await conn.close()

    join = getattr(conn, "join", None)
    if not callable(join):
        return

    is_alive = getattr(conn, "is_alive", None)
    if callable(is_alive) and not is_alive():
        return

    await asyncio.to_thread(join, join_timeout)
