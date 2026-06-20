from __future__ import annotations

from types import SimpleNamespace


def test_get_blob_store_rotates_when_blob_store_dir_changes(tmp_path, monkeypatch) -> None:
    from core.storage import blob_store
    from ports import app_context

    settings = SimpleNamespace(BLOB_STORE_DIR=str(tmp_path / "blob-a"), KV_STORE_BACKEND="memory")

    monkeypatch.setattr(app_context, "get_ctx_optional", lambda: None)
    monkeypatch.setattr(blob_store, "_get_settings", lambda: settings)
    monkeypatch.setattr(blob_store, "_BLOB_SINGLETON", None)

    first = blob_store.get_blob_store()
    settings.BLOB_STORE_DIR = str(tmp_path / "blob-b")
    second = blob_store.get_blob_store()

    assert first is not second
    assert first.root == tmp_path / "blob-a"
    assert second.root == tmp_path / "blob-b"


def test_get_kv_store_async_rotates_when_backend_changes(monkeypatch) -> None:
    from core.storage import blob_store
    from ports import app_context

    settings = SimpleNamespace(BLOB_STORE_DIR="/tmp/blob", KV_STORE_BACKEND="memory")
    sqlite_store = SimpleNamespace(kind="sqlite")

    monkeypatch.setattr(app_context, "get_ctx_optional", lambda: None)
    monkeypatch.setattr(blob_store, "_get_settings", lambda: settings)
    monkeypatch.setattr(blob_store, "_ASYNC_KV_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_ASYNC_KV_SINGLETON_KEY", "")
    monkeypatch.setattr(blob_store, "AsyncSQLiteKVStore", lambda: sqlite_store)

    first = blob_store.get_kv_store_async()
    settings.KV_STORE_BACKEND = "sqlite"
    second = blob_store.get_kv_store_async()

    assert first is not second
    assert second is sqlite_store


def test_get_kv_store_rotates_when_backend_changes(monkeypatch) -> None:
    from core.storage import blob_store
    from ports import app_context

    settings = SimpleNamespace(BLOB_STORE_DIR="/tmp/blob", KV_STORE_BACKEND="memory")
    sqlite_store = SimpleNamespace(kind="sqlite", get_json=lambda _key: None)

    monkeypatch.setattr(app_context, "get_ctx_optional", lambda: None)
    monkeypatch.setattr(blob_store, "_get_settings", lambda: settings)
    monkeypatch.setattr(blob_store, "_KV_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_KV_SINGLETON_KEY", "")
    monkeypatch.setattr(blob_store, "SQLiteKVStore", lambda: sqlite_store)

    first = blob_store.get_kv_store()
    settings.KV_STORE_BACKEND = "sqlite"
    second = blob_store.get_kv_store()

    assert first is not second
    assert second is sqlite_store


def test_get_kv_store_reuses_memory_fallback_while_sqlite_backend_still_unavailable(monkeypatch) -> None:
    from core.storage import blob_store
    from ports import app_context

    class FailingSQLiteKVStore:
        def get_json(self, _key: str):
            raise OSError("sqlite unavailable")

    settings = SimpleNamespace(BLOB_STORE_DIR="/tmp/blob", KV_STORE_BACKEND="sqlite")

    monkeypatch.setattr(app_context, "get_ctx_optional", lambda: None)
    monkeypatch.setattr(blob_store, "_get_settings", lambda: settings)
    monkeypatch.setattr(blob_store, "_KV_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_KV_SINGLETON_KEY", "")
    monkeypatch.setattr(blob_store, "SQLiteKVStore", FailingSQLiteKVStore)

    first = blob_store.get_kv_store()
    first.set_json("pending-share:pwd", {"password": "1234"})
    second = blob_store.get_kv_store()

    assert second is first
    assert second.get_json("pending-share:pwd") == {"password": "1234"}


def test_get_kv_store_async_reads_sync_memory_fallback_after_sqlite_probe_failure(monkeypatch) -> None:
    import asyncio

    from core.storage import blob_store
    from ports import app_context

    class FailingSQLiteKVStore:
        def get_json(self, _key: str):
            raise OSError("sqlite unavailable")

    class IsolatedAsyncSQLiteKVStore:
        async def get_json(self, _key: str):
            return None

    settings = SimpleNamespace(BLOB_STORE_DIR="/tmp/blob", KV_STORE_BACKEND="sqlite")

    monkeypatch.setattr(app_context, "get_ctx_optional", lambda: None)
    monkeypatch.setattr(blob_store, "_get_settings", lambda: settings)
    monkeypatch.setattr(blob_store, "_KV_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_KV_SINGLETON_KEY", "")
    monkeypatch.setattr(blob_store, "_ASYNC_KV_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_ASYNC_KV_SINGLETON_KEY", "")
    monkeypatch.setattr(blob_store, "SQLiteKVStore", FailingSQLiteKVStore)
    monkeypatch.setattr(blob_store, "AsyncSQLiteKVStore", IsolatedAsyncSQLiteKVStore)

    sync_store = blob_store.get_kv_store()
    sync_store.set_json("pending-share:pwd", {"password": "1234"})

    async_store = blob_store.get_kv_store_async()

    assert asyncio.run(async_store.get_json("pending-share:pwd")) == {"password": "1234"}


def test_get_kv_store_async_replaces_existing_sqlite_singleton_after_sync_fallback(monkeypatch) -> None:
    import asyncio

    from core.storage import blob_store
    from ports import app_context

    class FailingSQLiteKVStore:
        def get_json(self, _key: str):
            raise OSError("sqlite unavailable")

    class IsolatedAsyncSQLiteKVStore:
        async def get_json(self, _key: str):
            return None

    settings = SimpleNamespace(BLOB_STORE_DIR="/tmp/blob", KV_STORE_BACKEND="sqlite")

    monkeypatch.setattr(app_context, "get_ctx_optional", lambda: None)
    monkeypatch.setattr(blob_store, "_get_settings", lambda: settings)
    monkeypatch.setattr(blob_store, "_KV_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_KV_SINGLETON_KEY", "")
    monkeypatch.setattr(blob_store, "_ASYNC_KV_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_ASYNC_KV_SINGLETON_KEY", "")
    monkeypatch.setattr(blob_store, "SQLiteKVStore", FailingSQLiteKVStore)
    monkeypatch.setattr(blob_store, "AsyncSQLiteKVStore", IsolatedAsyncSQLiteKVStore)

    first_async_store = blob_store.get_kv_store_async()
    sync_store = blob_store.get_kv_store()
    sync_store.set_json("pending-share:pwd", {"password": "1234"})
    second_async_store = blob_store.get_kv_store_async()

    assert second_async_store is not first_async_store
    assert asyncio.run(second_async_store.get_json("pending-share:pwd")) == {"password": "1234"}
