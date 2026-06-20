from __future__ import annotations

import asyncio

import pytest

from core.db import async_pool
from core.db.pool_config import PoolConfig


class _FakeAsyncConnection:
    def __init__(self) -> None:
        self.statements: list[str] = []

    async def execute(self, statement: str) -> None:
        self.statements.append(statement)

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_async_pool_ensure_initialized_does_not_reenter_lock(monkeypatch, tmp_path) -> None:
    created: list[_FakeAsyncConnection] = []

    async def fake_connect(_db_path: str) -> _FakeAsyncConnection:
        conn = _FakeAsyncConnection()
        created.append(conn)
        return conn

    monkeypatch.setattr(async_pool.aiosqlite, "connect", fake_connect)
    pool = async_pool.AsyncConnectionPool(
        str(tmp_path / "async_pool.db"),
        PoolConfig(min_size=1, max_size=1, max_idle_time=60.0, connection_timeout=1.0),
    )

    await asyncio.wait_for(pool._ensure_initialized(), timeout=0.05)

    assert len(created) == 1
    assert pool.stats["idle"] == 1
    assert pool.stats["total_created"] == 1
