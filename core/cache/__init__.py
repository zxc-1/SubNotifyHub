"""Cache submodule - unified caching infrastructure.

This module provides a unified interface for caching, including:
- TTLCache: In-memory TTL cache with bounded size
- Persistent cache: SQLite-based key-value cache with TTL
- PosterCache: Disk-based image cache for poster/fanart

Usage:
    from core.cache import TTLCache, get_or_set, aget_or_set
    from core.cache import kv_cache_get_json, kv_cache_set_json
    from core.cache import PosterCache, PosterCacheConfig
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import persist_cache as _persist_cache
    from . import poster_cache as _poster_cache
    from . import poster_cache_evict as _poster_cache_evict
    from . import poster_cache_fetch as _poster_cache_fetch
    from . import poster_cache_fs as _poster_cache_fs
    from . import poster_cache_keys as _poster_cache_keys
    from . import ttl_cache as _ttl_cache

    TTLCache = _ttl_cache.TTLCache
    get_or_set = _ttl_cache.get_or_set
    aget_or_set = _ttl_cache.aget_or_set
    kv_cache_get_json = _persist_cache.kv_cache_get_json
    kv_cache_set_json = _persist_cache.kv_cache_set_json
    kv_cache_get_json_async = _persist_cache.kv_cache_get_json_async
    kv_cache_set_json_async = _persist_cache.kv_cache_set_json_async
    kv_cache_delete = _persist_cache.kv_cache_delete
    kv_cache_purge_expired = _persist_cache.kv_cache_purge_expired
    PosterCache = _poster_cache.PosterCache
    PosterCacheConfig = _poster_cache.PosterCacheConfig
    safe_url_for_log = _poster_cache_keys.safe_url_for_log
    sha1_text = _poster_cache_keys.sha1_text
    normalize_url_for_key = _poster_cache_keys.normalize_url_for_key
    guess_image_ext = _poster_cache_keys.guess_image_ext
    meta_path = _poster_cache_fs.meta_path
    load_meta = _poster_cache_fs.load_meta
    save_meta = _poster_cache_fs.save_meta
    probe_cached_hit_sync = _poster_cache_fs.probe_cached_hit_sync
    evict_cache = _poster_cache_evict.evict_cache
    download_image_bytes = _poster_cache_fetch.download_image_bytes

__all__ = [
    # ttl_cache
    "TTLCache",
    "get_or_set",
    "aget_or_set",
    # persist_cache
    "kv_cache_get_json",
    "kv_cache_set_json",
    "kv_cache_get_json_async",
    "kv_cache_set_json_async",
    "kv_cache_delete",
    "kv_cache_purge_expired",
    # poster_cache
    "PosterCache",
    "PosterCacheConfig",
    # poster_cache_keys
    "safe_url_for_log",
    "sha1_text",
    "normalize_url_for_key",
    "guess_image_ext",
    # poster_cache_fs
    "meta_path",
    "load_meta",
    "save_meta",
    "probe_cached_hit_sync",
    # poster_cache_evict
    "evict_cache",
    # poster_cache_fetch
    "download_image_bytes",
]

_EXPORT_MAP = {
    "TTLCache": ".ttl_cache",
    "get_or_set": ".ttl_cache",
    "aget_or_set": ".ttl_cache",
    "kv_cache_get_json": ".persist_cache",
    "kv_cache_set_json": ".persist_cache",
    "kv_cache_get_json_async": ".persist_cache",
    "kv_cache_set_json_async": ".persist_cache",
    "kv_cache_delete": ".persist_cache",
    "kv_cache_purge_expired": ".persist_cache",
    "PosterCache": ".poster_cache",
    "PosterCacheConfig": ".poster_cache",
    "safe_url_for_log": ".poster_cache_keys",
    "sha1_text": ".poster_cache_keys",
    "normalize_url_for_key": ".poster_cache_keys",
    "guess_image_ext": ".poster_cache_keys",
    "meta_path": ".poster_cache_fs",
    "load_meta": ".poster_cache_fs",
    "save_meta": ".poster_cache_fs",
    "probe_cached_hit_sync": ".poster_cache_fs",
    "evict_cache": ".poster_cache_evict",
    "download_image_bytes": ".poster_cache_fetch",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
