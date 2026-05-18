from __future__ import annotations

import asyncio
import threading
import time
from typing import Optional

import pytest

from core.db.aiosqlite_lifecycle import close_aiosqlite_connection


class FakeAioSqliteConnection:
    def __init__(self) -> None:
        self.closed = False
        self.join_timeout: Optional[float] = None
        self.join_thread: Optional[str] = None
        self._alive = True

    async def close(self) -> None:
        self.closed = True

    def is_alive(self) -> bool:
        return self._alive

    def join(self, timeout: Optional[float] = None) -> None:
        self.join_timeout = timeout
        self.join_thread = threading.current_thread().name
        self._alive = False


@pytest.mark.asyncio
async def test_close_aiosqlite_connection_joins_worker_after_close() -> None:
    conn = FakeAioSqliteConnection()

    await close_aiosqlite_connection(conn, join_timeout=0.25)

    assert conn.closed is True
    assert conn.join_timeout == 0.25
    assert conn.is_alive() is False


@pytest.mark.asyncio
async def test_close_aiosqlite_connection_runs_join_outside_event_loop_thread() -> None:
    conn = FakeAioSqliteConnection()
    event_loop_thread = threading.current_thread().name

    await close_aiosqlite_connection(conn)

    assert conn.join_thread is not None
    assert conn.join_thread != event_loop_thread


class SlowJoiningConnection(FakeAioSqliteConnection):
    def join(self, timeout: Optional[float] = None) -> None:
        time.sleep(0.05)
        super().join(timeout)


@pytest.mark.asyncio
async def test_close_aiosqlite_connection_does_not_block_event_loop_while_joining() -> None:
    conn = SlowJoiningConnection()
    marker = asyncio.create_task(asyncio.sleep(0.01))

    await close_aiosqlite_connection(conn)

    assert marker.done() is True
