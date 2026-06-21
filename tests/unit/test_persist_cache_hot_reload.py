from __future__ import annotations

from core.logging import get_biz_logger_adapter

logger = get_biz_logger_adapter(__name__)


def test_persist_cache_reopens_connection_when_db_path_changes(tmp_path):
    """Changing TG_BOT_DB_PATH at runtime should use the new DB path.

    This is a functional correctness issue after config hot-reload: persistent
    KV cache (and thus persistent dedup) must follow the updated DB path.

    Note: With the connection pool implementation, each call to _db_path() gets
    the current settings value, and the pool manager handles different paths
    as separate pools.
    """
    from core.cache import persist_cache
    from settings.all import Settings
    from settings.runtime import set_settings

    db1 = tmp_path / "a.db"
    db2 = tmp_path / "b.db"

    # Initial settings -> writes go to db1
    set_settings(Settings(TG_BOT_DB_PATH=str(db1)))
    persist_cache.kv_cache_set_json("k", {"v": 1}, ttl_sec=60)
    assert persist_cache.kv_cache_get_json("k") == {"v": 1}
    assert persist_cache._db_path() == str(db1)

    # Hot-reload settings -> should use db2
    set_settings(Settings(TG_BOT_DB_PATH=str(db2)))
    # db2 is a new database, so key "k" should not exist
    assert persist_cache.kv_cache_get_json("k") is None
    persist_cache.kv_cache_set_json("k", {"v": 2}, ttl_sec=60)
    assert persist_cache.kv_cache_get_json("k") == {"v": 2}
    assert persist_cache._db_path() == str(db2)

    # Cleanup: close pools
    try:
        persist_cache.close_cache_db()
    except Exception:
        logger.debug("cleanup failed", exc_info=True)

    # Switch back to db1 and verify data is still there
    set_settings(Settings(TG_BOT_DB_PATH=str(db1)))
    assert persist_cache.kv_cache_get_json("k") == {"v": 1}

    # Final cleanup
    try:
        persist_cache.close_cache_db()
    except Exception:
        logger.debug("final cleanup failed", exc_info=True)


def test_get_json_treats_exact_expiry_second_as_expired(tmp_path, monkeypatch):
    from core.cache import persist_cache
    from settings.all import Settings
    from settings.runtime import set_settings

    db_path = tmp_path / "exact-expiry.db"
    set_settings(Settings(TG_BOT_DB_PATH=str(db_path)))
    now = [1_700_000_000]
    monkeypatch.setattr(persist_cache.time, "time", lambda: now[0])

    try:
        persist_cache.kv_cache_set_json("k", {"v": 1}, ttl_sec=10)
        assert persist_cache.kv_cache_get_json("k") == {"v": 1}

        now[0] += 10

        assert persist_cache.kv_cache_get_json("k") is None
    finally:
        try:
            persist_cache.close_cache_db()
        except Exception:
            logger.debug("exact expiry cleanup failed", exc_info=True)


def test_set_json_if_absent_reclaims_expired_lock_without_prior_read(tmp_path, monkeypatch):
    from core.cache import persist_cache
    from settings.all import Settings
    from settings.runtime import set_settings

    db_path = tmp_path / "locks.db"
    set_settings(Settings(TG_BOT_DB_PATH=str(db_path)))
    now = [1_700_000_000]
    monkeypatch.setattr(persist_cache.time, "time", lambda: now[0])

    try:
        assert persist_cache.kv_cache_set_json_if_absent("daily-lock", {"owner": "old"}, ttl_sec=10) is True
        assert persist_cache.kv_cache_set_json_if_absent("daily-lock", {"owner": "blocked"}, ttl_sec=10) is False

        now[0] += 11

        assert persist_cache.kv_cache_set_json_if_absent("daily-lock", {"owner": "new"}, ttl_sec=10) is True
        assert persist_cache.kv_cache_get_json("daily-lock") == {"owner": "new"}
    finally:
        try:
            persist_cache.close_cache_db()
        except Exception:
            logger.debug("lock cleanup failed", exc_info=True)


def test_purge_expired_removes_exact_expiry_second(tmp_path, monkeypatch):
    import sqlite3

    from core.cache import persist_cache
    from settings.all import Settings
    from settings.runtime import set_settings

    db_path = tmp_path / "purge-exact-expiry.db"
    set_settings(Settings(TG_BOT_DB_PATH=str(db_path)))
    now = [1_700_000_000]
    monkeypatch.setattr(persist_cache.time, "time", lambda: now[0])

    try:
        persist_cache.kv_cache_set_json("purge-key", {"v": 1}, ttl_sec=10)

        now[0] += 10
        persist_cache.kv_cache_purge_expired(max_delete=10)

        with sqlite3.connect(db_path) as conn:
            remaining = conn.execute("SELECT COUNT(*) FROM kv_cache WHERE k=?", ("purge-key",)).fetchone()[0]
        assert remaining == 0
    finally:
        try:
            persist_cache.close_cache_db()
        except Exception:
            logger.debug("purge cleanup failed", exc_info=True)


def test_maintenance_treats_false_string_vacuum_as_disabled(monkeypatch):
    from types import SimpleNamespace

    from core.cache import persist_cache

    executed: list[str] = []

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql, *args):
            executed.append(str(sql))
            return self

    class FakePool:
        def connection(self, *args, **kwargs):
            return FakeConnection()

    monkeypatch.setattr(persist_cache, "_get_pool", lambda: FakePool())
    monkeypatch.setattr(persist_cache, "_ensure_tables", lambda conn: None)
    monkeypatch.setattr(persist_cache, "get_settings", lambda: SimpleNamespace(KV_CACHE_VACUUM="false"))
    monkeypatch.setattr(persist_cache.time, "time", lambda: 1_700_000_000.0)
    monkeypatch.setattr(persist_cache, "_LAST_CHECKPOINT_TS", 1_700_000_000.0)
    monkeypatch.setattr(persist_cache, "_LAST_VACUUM_TS", 0.0)

    persist_cache._maintenance_throttled()

    assert "VACUUM;" not in executed


def test_close_cache_db_closes_all_hot_reload_pools(tmp_path):
    from core.cache import persist_cache
    from core.db.pool_manager import close_all_pools, get_all_pool_stats
    from settings.all import Settings
    from settings.runtime import set_settings

    db1 = tmp_path / "close-a.db"
    db2 = tmp_path / "close-b.db"

    try:
        set_settings(Settings(TG_BOT_DB_PATH=str(db1)))
        persist_cache.kv_cache_set_json("k1", {"v": 1}, ttl_sec=60)

        set_settings(Settings(TG_BOT_DB_PATH=str(db2)))
        persist_cache.kv_cache_set_json("k2", {"v": 2}, ttl_sec=60)

        pools = get_all_pool_stats()["sync_pools"]
        assert str(db1) in pools
        assert str(db2) in pools

        persist_cache.close_cache_db()

        pools = get_all_pool_stats()["sync_pools"]
        assert str(db1) not in pools
        assert str(db2) not in pools
    finally:
        close_all_pools()
        set_settings(None)
