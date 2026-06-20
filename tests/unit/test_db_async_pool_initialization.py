from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from core.db.pool_config import PoolConfig


class _FakeAioSqliteConnection:
    def __init__(self) -> None:
        self.closed = False

    async def execute(self, _sql: str) -> None:
        return None

    async def close(self) -> None:
        self.closed = True

    def is_alive(self) -> bool:
        return False


@pytest.mark.asyncio
async def test_async_pool_acquire_initializes_min_connections_without_deadlock(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.db import async_pool as async_pool_module

    created: list[_FakeAioSqliteConnection] = []

    async def fake_connect(_db_path: str) -> _FakeAioSqliteConnection:
        conn = _FakeAioSqliteConnection()
        created.append(conn)
        return conn

    monkeypatch.setattr(async_pool_module, "aiosqlite", SimpleNamespace(connect=fake_connect))

    pool = async_pool_module.AsyncConnectionPool(
        "fake.db",
        PoolConfig(min_size=1, max_size=1, connection_timeout=0.01),
    )

    conn = await asyncio.wait_for(pool.acquire(timeout=0.01), timeout=0.2)

    assert conn is created[0]
    assert pool.stats["total_created"] == 1
    await pool.release(conn, discard=True)
