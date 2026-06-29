from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .failed_updates import _migrate_failed_update_columns
from .hotlist import _migrate_hotlist_auto_state, _migrate_hotlist_list_keys
from .offline import _ensure_legacy_offline_seen_index, _migrate_offline_seen_columns, _migrate_pending_offline_dup_columns
from .share_map import _backfill_share_content_hash, _rebuild_share_tmdb_map_if_needed, ensure_share_map_columns

MigrationFn = Callable[[Any], None]

MIGRATION_REGISTRY: dict[str, tuple[MigrationFn, ...]] = {
    "share_map": (ensure_share_map_columns, _backfill_share_content_hash, _rebuild_share_tmdb_map_if_needed),
    "offline": (_ensure_legacy_offline_seen_index, _migrate_offline_seen_columns, _migrate_pending_offline_dup_columns),
    "hotlist": (_migrate_hotlist_auto_state, _migrate_hotlist_list_keys),
    "failed_updates": (_migrate_failed_update_columns,),
}
