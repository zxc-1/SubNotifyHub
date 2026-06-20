from __future__ import annotations

import pytest

from core.db import pool_manager
from core.db.pool_config import PoolConfig


def test_get_sync_pool_recreates_pool_when_config_changes(tmp_path) -> None:
    pool_manager.close_all_pools()
    db_path = str(tmp_path / "sync_pool_config.db")
    first_config = PoolConfig(min_size=0, max_size=1, max_idle_time=60.0, connection_timeout=1.0)
    second_config = PoolConfig(min_size=0, max_size=2, max_idle_time=60.0, connection_timeout=1.0)

    try:
        first = pool_manager.get_sync_pool(db_path, first_config)
        second = pool_manager.get_sync_pool(db_path, second_config)

        assert second is not first
        assert first.is_closed is True
        assert second.stats["db_path"] == db_path
    finally:
        pool_manager.remove_sync_pool(db_path, close=True, timeout=1.0)
        pool_manager.close_all_pools(timeout=1.0)


@pytest.mark.asyncio
async def test_get_async_pool_recreates_pool_when_config_changes(monkeypatch, tmp_path) -> None:
    await pool_manager.close_all_async_pools(timeout=1.0)
    db_path = str(tmp_path / "async_pool_config.db")
    first_config = PoolConfig(min_size=0, max_size=1, max_idle_time=60.0, connection_timeout=1.0)
    second_config = PoolConfig(min_size=0, max_size=2, max_idle_time=60.0, connection_timeout=1.0)
    created: list[object] = []

    class _FakeAsyncPool:
        def __init__(self, db_path: str, config: PoolConfig) -> None:
            self.db_path = db_path
            self.config = config
            self.closed = False
            created.append(self)

        @property
        def stats(self) -> dict[str, object]:
            return {"active": 0, "idle": 0, "db_path": self.db_path}

        async def close(self, timeout: float = 5.0) -> None:
            del timeout
            self.closed = True

    monkeypatch.setattr("core.db.async_pool.AsyncConnectionPool", _FakeAsyncPool)

    try:
        first = pool_manager.get_async_pool(db_path, first_config)
        second = pool_manager.get_async_pool(db_path, second_config)

        assert second is not first
        assert len(created) == 2
        assert second.config == second_config

        await pool_manager.close_all_async_pools(timeout=1.0)
        assert first.closed is True
        assert second.closed is True
    finally:
        await pool_manager.close_all_async_pools(timeout=1.0)
