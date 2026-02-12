from __future__ import annotations

import logging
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
    from settings.all import Settings
    from settings.runtime import set_settings
    from core.cache import persist_cache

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
