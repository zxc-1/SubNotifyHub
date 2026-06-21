from __future__ import annotations


def test_get_sync_pool_rebuilds_when_config_changes(tmp_path) -> None:
    from core.db.pool_config import PoolConfig
    from core.db.pool_manager import get_sync_pool, remove_sync_pool

    db_path = str(tmp_path / "pool.db")
    first_config = PoolConfig(min_size=0, max_size=1, connection_timeout=1.0)
    second_config = PoolConfig(min_size=0, max_size=1, connection_timeout=2.0)

    first = get_sync_pool(db_path, first_config)
    try:
        second = get_sync_pool(db_path, second_config)

        assert second is not first
        assert second.is_closed is False
        assert first.is_closed is True
        assert second.stats["db_path"] == db_path
    finally:
        remove_sync_pool(db_path, close=True)


def test_get_async_pool_rebuilds_when_config_changes(tmp_path, monkeypatch) -> None:
    import asyncio

    import core.db.async_pool as async_pool_module
    from core.db.pool_config import PoolConfig
    from core.db.pool_manager import get_async_pool, remove_async_pool

    class _FakeAsyncConnectionPool:
        def __init__(self, db_path: str, config: PoolConfig) -> None:
            self._db_path = db_path
            self._config = config
            self.is_closed = False

        async def close(self, timeout: float = 5.0) -> None:
            self.is_closed = True

        @property
        def stats(self) -> dict[str, object]:
            return {"db_path": self._db_path, "active": 0, "idle": 0}

    monkeypatch.setattr(async_pool_module, "AsyncConnectionPool", _FakeAsyncConnectionPool)

    db_path = str(tmp_path / "async_pool.db")
    first_config = PoolConfig(min_size=0, max_size=1, connection_timeout=1.0)
    second_config = PoolConfig(min_size=0, max_size=1, connection_timeout=2.0)

    first = get_async_pool(db_path, first_config)
    try:
        second = get_async_pool(db_path, second_config)

        assert second is not first
        assert second.is_closed is False
        assert first.is_closed is True
        assert second.stats["db_path"] == db_path
    finally:
        asyncio.run(remove_async_pool(db_path, close=True))
