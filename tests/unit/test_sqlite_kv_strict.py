import sqlite3
from types import SimpleNamespace

import pytest

from core.cache import persist_cache
from core.storage.blob_store import AsyncSQLiteKVStore


@pytest.fixture
def sqlite_db(tmp_path, monkeypatch):
    db_path = tmp_path / "strict-kv.db"
    monkeypatch.setattr(persist_cache, "_db_path", lambda: str(db_path))
    monkeypatch.setattr(persist_cache, "get_settings", lambda: SimpleNamespace(KV_CACHE_MAX_BYTES=8192))
    try:
        yield db_path
    finally:
        persist_cache.close_cache_db()


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["get", "set"])
async def test_sqlite_default_cache_remains_best_effort_on_sql_failure(monkeypatch, operation):
    def unavailable_pool():
        raise sqlite3.OperationalError("test SQLite unavailable")

    monkeypatch.setattr(persist_cache, "_get_pool", unavailable_pool)
    store = AsyncSQLiteKVStore()
    if operation == "get":
        assert await store.get_json("sample") is None
    else:
        assert await store.set_json("sample", {"version": 1}) is None


@pytest.mark.asyncio
async def test_default_sqlite_store_keeps_legacy_cache_helper_signatures(monkeypatch):
    saved = {}

    def legacy_get(key):
        return saved.get(key)

    def legacy_set(key, value, *, ttl_sec=None):
        saved[key] = value
        assert ttl_sec == 60

    monkeypatch.setattr(persist_cache, "kv_cache_get_json", legacy_get)
    monkeypatch.setattr(persist_cache, "kv_cache_set_json", legacy_set)
    store = AsyncSQLiteKVStore()
    await store.set_json("sample", {"version": 1}, ttl_sec=60)
    assert await store.get_json("sample") == {"version": 1}


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["get", "set"])
async def test_strict_sqlite_cache_propagates_sql_failure(monkeypatch, operation):
    def unavailable_pool():
        raise sqlite3.OperationalError("test SQLite unavailable")

    monkeypatch.setattr(persist_cache, "_get_pool", unavailable_pool)
    store = AsyncSQLiteKVStore(strict=True)
    with pytest.raises(sqlite3.OperationalError, match="test SQLite unavailable"):
        if operation == "get":
            await store.get_json("sample")
        else:
            await store.set_json("sample", {"version": 1})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value,ttl,error",
    [
        (object(), None, TypeError),
        ({"payload": "x" * 8192}, None, ValueError),
        ({"version": 1}, "invalid-ttl", ValueError),
    ],
)
async def test_strict_sqlite_write_cannot_silently_skip_invalid_payload(sqlite_db, value, ttl, error):
    store = AsyncSQLiteKVStore(strict=True)
    with pytest.raises(error):
        await store.set_json("sample", value, ttl_sec=ttl)
    assert await store.get_json("sample") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [object(), {"payload": "x" * 8192}])
async def test_default_sqlite_cache_keeps_skipping_invalid_payload(sqlite_db, value):
    store = AsyncSQLiteKVStore()
    assert await store.set_json("sample", value) is None
    assert await store.get_json("sample") is None


@pytest.mark.asyncio
async def test_strict_sqlite_write_propagates_real_statement_error(sqlite_db):
    store = AsyncSQLiteKVStore(strict=True)
    await store.set_json("existing", {"version": 1})
    with sqlite3.connect(sqlite_db) as conn:
        conn.execute("CREATE TRIGGER reject_writes BEFORE INSERT ON kv_cache BEGIN SELECT RAISE(ABORT, 'test write rejected'); END")
    with pytest.raises(sqlite3.IntegrityError, match="test write rejected"):
        await store.set_json("new", {"version": 2})
    assert await store.get_json("new") is None
    assert await store.get_json("existing") == {"version": 1}
    assert await AsyncSQLiteKVStore().set_json("new", {"version": 2}) is None
