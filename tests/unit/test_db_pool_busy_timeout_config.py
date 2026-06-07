from __future__ import annotations

import pytest

from core.db.async_pool import AsyncConnectionPool
from core.db.pool_config import PoolConfig
from core.db.sync_pool import SyncConnectionPool
from settings import timeouts


def test_sync_pool_uses_db_busy_timeout_setting(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(timeouts, "get_db_busy_timeout_ms", lambda: 4321)
    pool = SyncConnectionPool(
        str(tmp_path / "sync.db"),
        PoolConfig(min_size=0, max_size=1, connection_timeout=1.0),
    )

    conn = pool.acquire()
    try:
        busy_timeout = conn.execute("PRAGMA busy_timeout;").fetchone()[0]
    finally:
        pool.release(conn)
        pool.close(timeout=0.01)

    assert busy_timeout == 4321


@pytest.mark.asyncio
async def test_async_pool_uses_db_busy_timeout_setting(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setattr(timeouts, "get_db_busy_timeout_ms", lambda: 5432)
    pool = AsyncConnectionPool(
        str(tmp_path / "async.db"),
        PoolConfig(min_size=0, max_size=1, connection_timeout=1.0),
    )

    conn = await pool.acquire()
    try:
        cursor = await conn.execute("PRAGMA busy_timeout;")
        row = await cursor.fetchone()
    finally:
        await pool.release(conn)
        await pool.close(timeout=0.01)

    assert row[0] == 5432
