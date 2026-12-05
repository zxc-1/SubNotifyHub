from __future__ import annotations

from pathlib import Path


def test_get_blob_store_rebuilds_when_blob_store_dir_changes(tmp_path, monkeypatch) -> None:
    from core.storage import blob_store
    from ports import app_context
    from settings.all import Settings
    from settings.runtime import set_settings

    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    # 别的用例起过 lifespan 没收尾时，进程级 ctx 还挂着旧的 blob_store，get_blob_store() 会直接返回它。
    monkeypatch.setattr(app_context, "_CTX_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_BLOB_SINGLETON", None)

    try:
        set_settings(Settings(BLOB_STORE_DIR=str(first_dir)))
        first = blob_store.get_blob_store()

        set_settings(Settings(BLOB_STORE_DIR=str(second_dir)))
        second = blob_store.get_blob_store()

        assert isinstance(first, blob_store.FSBlobStore)
        assert isinstance(second, blob_store.FSBlobStore)
        assert Path(second.root) == second_dir
        assert second is not first
    finally:
        set_settings(None)
        monkeypatch.setattr(blob_store, "_BLOB_SINGLETON", None)


def test_get_kv_store_rebuilds_when_backend_changes(monkeypatch) -> None:
    from core.storage import blob_store
    from ports import app_context
    from settings.all import Settings
    from settings.runtime import set_settings

    class _FakeSQLiteKVStore:
        def get_json(self, _key: str):
            return None

        def set_json(self, _key: str, _value, *, ttl_sec: int | None = None) -> None:
            return None

        def delete(self, _key: str) -> None:
            return None

        def purge_expired(self, *, max_delete: int = 200) -> None:
            return None

    # 和上面的 blob 用例一样：别的用例留下的进程级 ctx 带着 kv_store 时，get_kv_store() 会直接返回它，后端切换就测不到
    monkeypatch.setattr(app_context, "_CTX_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_KV_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_KV_SINGLETON_BACKEND", None)
    monkeypatch.setattr(blob_store, "SQLiteKVStore", _FakeSQLiteKVStore)

    try:
        set_settings(Settings(KV_STORE_BACKEND="memory"))
        first = blob_store.get_kv_store()

        set_settings(Settings(KV_STORE_BACKEND="sqlite"))
        second = blob_store.get_kv_store()

        assert isinstance(first, blob_store.MemoryKVStore)
        assert isinstance(second, _FakeSQLiteKVStore)
        assert second is not first
    finally:
        set_settings(None)
        monkeypatch.setattr(blob_store, "_KV_SINGLETON", None)
        monkeypatch.setattr(blob_store, "_KV_SINGLETON_BACKEND", None)


def test_get_kv_store_retries_sqlite_after_memory_fallback(monkeypatch) -> None:
    from core.storage import blob_store
    from ports import app_context
    from settings.all import Settings
    from settings.runtime import set_settings

    class _FlakySQLiteKVStore:
        fail_probe = True

        def get_json(self, _key: str):
            if self.fail_probe:
                raise RuntimeError("sqlite temporarily unavailable")
            return None

        def set_json(self, _key: str, _value, *, ttl_sec: int | None = None) -> None:
            return None

        def delete(self, _key: str) -> None:
            return None

        def purge_expired(self, *, max_delete: int = 200) -> None:
            return None

    # 和上面的 blob 用例一样：别的用例留下的进程级 ctx 带着 kv_store 时，get_kv_store() 会直接返回它，后端切换就测不到
    monkeypatch.setattr(app_context, "_CTX_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_KV_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_KV_SINGLETON_BACKEND", None)
    monkeypatch.setattr(blob_store, "SQLiteKVStore", _FlakySQLiteKVStore)

    try:
        set_settings(Settings(KV_STORE_BACKEND="sqlite"))
        first = blob_store.get_kv_store()
        assert isinstance(first, blob_store.MemoryKVStore)

        _FlakySQLiteKVStore.fail_probe = False
        second = blob_store.get_kv_store()

        assert isinstance(second, _FlakySQLiteKVStore)
        assert second is not first
    finally:
        set_settings(None)
        monkeypatch.setattr(blob_store, "_KV_SINGLETON", None)
        monkeypatch.setattr(blob_store, "_KV_SINGLETON_BACKEND", None)


def test_get_kv_store_async_rebuilds_when_backend_changes(monkeypatch) -> None:
    from core.storage import blob_store
    from ports import app_context
    from settings.all import Settings
    from settings.runtime import set_settings

    class _FakeAsyncSQLiteKVStore:
        async def get_json(self, _key: str):
            return None

        async def set_json(self, _key: str, _value, *, ttl_sec: int | None = None) -> None:
            return None

        async def delete(self, _key: str) -> None:
            return None

        async def purge_expired(self, *, max_delete: int = 200) -> None:
            return None

    # 和上面的 blob 用例一样：别的用例留下的进程级 ctx 带着 async_kv_store 时，get_kv_store_async() 会直接返回它
    monkeypatch.setattr(app_context, "_CTX_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_ASYNC_KV_SINGLETON", None)
    monkeypatch.setattr(blob_store, "_ASYNC_KV_SINGLETON_BACKEND", None)
    monkeypatch.setattr(blob_store, "AsyncSQLiteKVStore", _FakeAsyncSQLiteKVStore)

    try:
        set_settings(Settings(KV_STORE_BACKEND="memory"))
        first = blob_store.get_kv_store_async()

        set_settings(Settings(KV_STORE_BACKEND="sqlite"))
        second = blob_store.get_kv_store_async()

        assert isinstance(first, blob_store.AsyncMemoryKVStore)
        assert isinstance(second, _FakeAsyncSQLiteKVStore)
        assert second is not first
    finally:
        set_settings(None)
        monkeypatch.setattr(blob_store, "_ASYNC_KV_SINGLETON", None)
        monkeypatch.setattr(blob_store, "_ASYNC_KV_SINGLETON_BACKEND", None)
