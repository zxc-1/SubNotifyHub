"""tg_bot storage package.

This package is the canonical home for the bot's SQLite storage.

Compatibility:
- `import tg_bot.storage` continues to work (now as a package).
- Legacy shims have been removed; import from `tg_bot.storage`
  importable and re-export the same public APIs.

Public functions are re-exported here for convenience.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core import cache as _core_cache
    from tg_bot import settings as _tg_bot_settings

    from . import db as _db
    from . import schema as _schema
    from .tables import failed_updates as _failed_updates
    from .tables import offline as _offline
    from .tables import pending_choice as _pending_choice
    from .tables import pending_rule_input as _pending_rule_input
    from .tables import share_map as _share_map
    from .tables import title_series as _title_series
    from .tables import user_settings as _user_settings

    get_settings = _tg_bot_settings.get_settings
    init_db = _schema.init_db
    get_mapping = _share_map.get_mapping
    upsert_mapping = _share_map.upsert_mapping
    delete_mapping = _share_map.delete_mapping
    create_pending_choice = _pending_choice.create_pending_choice
    get_pending_choice = _pending_choice.get_pending_choice
    delete_pending_choice = _pending_choice.delete_pending_choice
    cleanup_pending = _pending_choice.cleanup_pending
    upsert_pending_rule_input = _pending_rule_input.upsert_pending_rule_input
    get_pending_rule_input = _pending_rule_input.get_pending_rule_input
    delete_pending_rule_input = _pending_rule_input.delete_pending_rule_input
    cleanup_pending_rule_input = _pending_rule_input.cleanup_pending_rule_input
    get_title_mapping = _title_series.get_title_mapping
    upsert_title_mapping = _title_series.upsert_title_mapping
    get_series_mapping = _title_series.get_series_mapping
    delete_title_mappings_by_tmdb_id = _title_series.delete_title_mappings_by_tmdb_id
    delete_series_mappings_by_tmdb_id = _title_series.delete_series_mappings_by_tmdb_id
    upsert_series_mapping = _title_series.upsert_series_mapping
    offline_dedup_purge = _offline.offline_dedup_purge
    offline_dedup_mark_if_new = _offline.offline_dedup_mark_if_new
    offline_dedup_filter_new = _offline.offline_dedup_filter_new
    offline_seen_bump = _offline.offline_seen_bump
    create_pending_offline_dup = _offline.create_pending_offline_dup
    get_pending_offline_dup = _offline.get_pending_offline_dup
    delete_pending_offline_dup = _offline.delete_pending_offline_dup
    cleanup_pending_offline_dup = _offline.cleanup_pending_offline_dup
    get_lixian_dir_pick_mode = _user_settings.get_lixian_dir_pick_mode
    set_lixian_dir_pick_mode = _user_settings.set_lixian_dir_pick_mode
    toggle_lixian_dir_pick_mode = _user_settings.toggle_lixian_dir_pick_mode
    record_failed_update = _failed_updates.record_failed_update
    list_failed_updates = _failed_updates.list_failed_updates
    get_failed_update_detail = _failed_updates.get_failed_update_detail
    purge_failed_updates_throttled = _failed_updates.purge_failed_updates_throttled
    kv_cache_get_json = _core_cache.kv_cache_get_json
    kv_cache_set_json = _core_cache.kv_cache_set_json
    kv_cache_purge_expired = _core_cache.kv_cache_purge_expired
    logger = _db.logger

__all__ = [
    # settings
    "get_settings",
    # schema
    "init_db",
    # share map
    "get_mapping",
    "upsert_mapping",
    "delete_mapping",
    # pending choice
    "create_pending_choice",
    "get_pending_choice",
    "delete_pending_choice",
    "cleanup_pending",
    # pending rule input
    "upsert_pending_rule_input",
    "get_pending_rule_input",
    "delete_pending_rule_input",
    "cleanup_pending_rule_input",
    # title/series
    "get_title_mapping",
    "upsert_title_mapping",
    "get_series_mapping",
    "delete_title_mappings_by_tmdb_id",
    "delete_series_mappings_by_tmdb_id",
    "upsert_series_mapping",
    # offline dedup
    "offline_dedup_purge",
    "offline_dedup_mark_if_new",
    "offline_dedup_filter_new",
    "offline_seen_bump",
    "create_pending_offline_dup",
    "get_pending_offline_dup",
    "delete_pending_offline_dup",
    "cleanup_pending_offline_dup",
    # user settings
    "get_lixian_dir_pick_mode",
    "set_lixian_dir_pick_mode",
    "toggle_lixian_dir_pick_mode",
    # failed updates
    "record_failed_update",
    "list_failed_updates",
    "get_failed_update_detail",
    "purge_failed_updates_throttled",
    # kv cache
    "kv_cache_get_json",
    "kv_cache_set_json",
    "kv_cache_purge_expired",
    # logger
    "logger",
]

_EXPORT_MAP = {
    "get_settings": "..settings",
    "init_db": ".schema",
    "get_mapping": ".tables.share_map",
    "upsert_mapping": ".tables.share_map",
    "delete_mapping": ".tables.share_map",
    "create_pending_choice": ".tables.pending_choice",
    "get_pending_choice": ".tables.pending_choice",
    "delete_pending_choice": ".tables.pending_choice",
    "cleanup_pending": ".tables.pending_choice",
    "upsert_pending_rule_input": ".tables.pending_rule_input",
    "get_pending_rule_input": ".tables.pending_rule_input",
    "delete_pending_rule_input": ".tables.pending_rule_input",
    "cleanup_pending_rule_input": ".tables.pending_rule_input",
    "get_title_mapping": ".tables.title_series",
    "upsert_title_mapping": ".tables.title_series",
    "get_series_mapping": ".tables.title_series",
    "delete_title_mappings_by_tmdb_id": ".tables.title_series",
    "delete_series_mappings_by_tmdb_id": ".tables.title_series",
    "upsert_series_mapping": ".tables.title_series",
    "offline_dedup_purge": ".tables.offline",
    "offline_dedup_mark_if_new": ".tables.offline",
    "offline_dedup_filter_new": ".tables.offline",
    "offline_seen_bump": ".tables.offline",
    "create_pending_offline_dup": ".tables.offline",
    "get_pending_offline_dup": ".tables.offline",
    "delete_pending_offline_dup": ".tables.offline",
    "cleanup_pending_offline_dup": ".tables.offline",
    "get_lixian_dir_pick_mode": ".tables.user_settings",
    "set_lixian_dir_pick_mode": ".tables.user_settings",
    "toggle_lixian_dir_pick_mode": ".tables.user_settings",
    "record_failed_update": ".tables.failed_updates",
    "list_failed_updates": ".tables.failed_updates",
    "get_failed_update_detail": ".tables.failed_updates",
    "purge_failed_updates_throttled": ".tables.failed_updates",
    "kv_cache_get_json": "core.cache",
    "kv_cache_set_json": "core.cache",
    "kv_cache_purge_expired": "core.cache",
    "logger": ".db",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
