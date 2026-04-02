from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
CACHE_INIT = ROOT / "core/cache/__init__.py"
HTTP_INIT = ROOT / "core/http/__init__.py"


def _load_module(module_name: str, file_path: Path, package_name: str, monkeypatch, extra_modules: dict[str, ModuleType]) -> ModuleType:
    module = ModuleType(module_name)
    module.__file__ = str(file_path)
    module.__package__ = package_name

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, module_name, module)
    for name, value in extra_modules.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(file_path.read_text(encoding="utf-8"), str(file_path), "exec"), module.__dict__)
    return module


def test_core_cache_package_follows_live_exports(monkeypatch) -> None:
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    cache_pkg = ModuleType("core.cache")
    cache_pkg.__path__ = []  # type: ignore[attr-defined]

    persist_cache = ModuleType("core.cache.persist_cache")
    persist_cache.kv_cache_delete = object()
    persist_cache.kv_cache_get_json = object()
    persist_cache.kv_cache_get_json_async = object()
    persist_cache.kv_cache_purge_expired = object()
    persist_cache.kv_cache_set_json = object()
    persist_cache.kv_cache_set_json_async = object()

    poster_cache = ModuleType("core.cache.poster_cache")
    poster_cache.PosterCache = object()
    poster_cache.PosterCacheConfig = object()

    poster_cache_evict = ModuleType("core.cache.poster_cache_evict")
    poster_cache_evict.evict_cache = object()

    poster_cache_fetch = ModuleType("core.cache.poster_cache_fetch")
    poster_cache_fetch.download_image_bytes = object()

    poster_cache_fs = ModuleType("core.cache.poster_cache_fs")
    poster_cache_fs.load_meta = object()
    poster_cache_fs.meta_path = object()
    poster_cache_fs.probe_cached_hit_sync = object()
    poster_cache_fs.save_meta = object()

    poster_cache_keys = ModuleType("core.cache.poster_cache_keys")
    poster_cache_keys.guess_image_ext = object()
    poster_cache_keys.normalize_url_for_key = object()
    poster_cache_keys.safe_url_for_log = object()
    poster_cache_keys.sha1_text = object()

    ttl_cache = ModuleType("core.cache.ttl_cache")
    ttl_cache.TTLCache = object()
    ttl_cache.aget_or_set = object()
    ttl_cache.get_or_set = object()

    extra = {
        "core": core_pkg,
        "core.cache": cache_pkg,
        "core.cache.persist_cache": persist_cache,
        "core.cache.poster_cache": poster_cache,
        "core.cache.poster_cache_evict": poster_cache_evict,
        "core.cache.poster_cache_fetch": poster_cache_fetch,
        "core.cache.poster_cache_fs": poster_cache_fs,
        "core.cache.poster_cache_keys": poster_cache_keys,
        "core.cache.ttl_cache": ttl_cache,
    }

    cache_init = _load_module("core.cache", CACHE_INIT, "core.cache", monkeypatch, extra)

    new_ttl_cache = object()
    new_cache_get = object()
    new_poster_cache = object()
    new_guess_image_ext = object()
    new_meta_path = object()
    new_evict_cache = object()
    new_download_image_bytes = object()
    ttl_cache.TTLCache = new_ttl_cache
    persist_cache.kv_cache_get_json = new_cache_get
    poster_cache.PosterCache = new_poster_cache
    poster_cache_keys.guess_image_ext = new_guess_image_ext
    poster_cache_fs.meta_path = new_meta_path
    poster_cache_evict.evict_cache = new_evict_cache
    poster_cache_fetch.download_image_bytes = new_download_image_bytes

    assert cache_init.TTLCache is new_ttl_cache
    assert cache_init.kv_cache_get_json is new_cache_get
    assert cache_init.PosterCache is new_poster_cache
    assert cache_init.guess_image_ext is new_guess_image_ext
    assert cache_init.meta_path is new_meta_path
    assert cache_init.evict_cache is new_evict_cache
    assert cache_init.download_image_bytes is new_download_image_bytes


def test_core_http_package_follows_live_exports(monkeypatch) -> None:
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    http_pkg = ModuleType("core.http")
    http_pkg.__path__ = []  # type: ignore[attr-defined]

    clients = ModuleType("core.http.clients")
    clients.close_http_client = object()
    clients.create_http_client = object()
    clients.get_http_client = object()

    exception_handler = ModuleType("core.http.exception_handler")
    exception_handler.NON_RETRYABLE_HTTP_EXCEPTIONS = object()
    exception_handler.RETRYABLE_HTTP_EXCEPTIONS = object()
    exception_handler.HttpRetryStrategy = object()
    exception_handler.async_http_safe_context = object()
    exception_handler.http_safe_context = object()
    exception_handler.is_client_error = object()
    exception_handler.is_connection_error = object()
    exception_handler.is_retryable_http_exception = object()
    exception_handler.is_server_error = object()
    exception_handler.is_timeout_error = object()
    exception_handler.with_http_retry = object()

    retry = ModuleType("core.http.retry")
    retry.async_request_with_retry = object()
    retry.async_request_with_retry_bytes = object()
    retry.async_request_with_retry_json = object()
    retry.async_request_with_retry_text = object()

    extra = {
        "core": core_pkg,
        "core.http": http_pkg,
        "core.http.clients": clients,
        "core.http.exception_handler": exception_handler,
        "core.http.retry": retry,
    }

    http_init = _load_module("core.http", HTTP_INIT, "core.http", monkeypatch, extra)

    new_get_http_client = object()
    new_async_request_with_retry = object()
    new_http_retry_strategy = object()
    new_http_safe_context = object()
    new_retryable_exceptions = object()
    clients.get_http_client = new_get_http_client
    retry.async_request_with_retry = new_async_request_with_retry
    exception_handler.HttpRetryStrategy = new_http_retry_strategy
    exception_handler.http_safe_context = new_http_safe_context
    exception_handler.RETRYABLE_HTTP_EXCEPTIONS = new_retryable_exceptions

    assert http_init.get_http_client is new_get_http_client
    assert http_init.async_request_with_retry is new_async_request_with_retry
    assert http_init.HttpRetryStrategy is new_http_retry_strategy
    assert http_init.http_safe_context is new_http_safe_context
    assert http_init.RETRYABLE_HTTP_EXCEPTIONS is new_retryable_exceptions


def test_core_cache_http_package_sources_do_not_keep_static_re_exports() -> None:
    cache_source = CACHE_INIT.read_text(encoding="utf-8")
    http_source = HTTP_INIT.read_text(encoding="utf-8")

    assert "from .persist_cache import (" not in cache_source
    assert "from .poster_cache import (" not in cache_source
    assert "from .poster_cache_keys import (" not in cache_source
    assert "from .ttl_cache import (" not in cache_source
    assert "from .clients import (" not in http_source
    assert "from .exception_handler import (" not in http_source
    assert "from .retry import (" not in http_source
