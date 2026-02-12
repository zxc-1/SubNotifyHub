from __future__ import annotations

"""tg_bot storage package.

This package is the canonical home for the bot's SQLite storage.

Compatibility:
- `import tg_bot.storage` continues to work (now as a package).
- Legacy shims have been removed; import from `tg_bot.storage`
  importable and re-export the same public APIs.

Public functions are re-exported here for convenience.
"""

# DB + schema
from .schema import init_db

# Share-code -> TMDB map
from .tables.share_map import delete_mapping, get_mapping, upsert_mapping

# Pending choice flow
from .tables.pending_choice import (
    cleanup_pending,
    create_pending_choice,
    delete_pending_choice,
    get_pending_choice,
)

# Pending rule input (hotlist rule editor)
from .tables.pending_rule_input import (
    cleanup_pending_rule_input,
    delete_pending_rule_input,
    get_pending_rule_input,
    upsert_pending_rule_input,
)

# Learned title/series mappings
from .tables.title_series import (
    get_series_mapping,
    get_title_mapping,
    delete_series_mappings_by_tmdb_id,
    delete_title_mappings_by_tmdb_id,
    upsert_series_mapping,
    upsert_title_mapping,
)

# Offline dedup + pending offline dup decisions
from .tables.offline import (
    cleanup_pending_offline_dup,
    create_pending_offline_dup,
    delete_pending_offline_dup,
    get_pending_offline_dup,
    offline_dedup_filter_new,
    offline_dedup_mark_if_new,
    offline_dedup_purge,
    offline_seen_bump,
)

# User settings
from .tables.user_settings import (
    get_lixian_dir_pick_mode,
    set_lixian_dir_pick_mode,
    toggle_lixian_dir_pick_mode,
)

# Failed updates (dead-letter)
from .tables.failed_updates import (
    list_failed_updates,
    purge_failed_updates_throttled,
    record_failed_update,
    get_failed_update_detail,
)

# Re-export logger + get_settings (compat)
from .db import logger  # noqa: F401
from ..settings import get_settings  # noqa: F401

# KV cache (SQLite) utilities live in core/persist_cache.py
from core.cache import (
    kv_cache_get_json,  # noqa: F401
    kv_cache_purge_expired,  # noqa: F401
    kv_cache_set_json,  # noqa: F401
)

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
