from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .failed_updates import migrate_failed_update_columns
from .hotlist import migrate_hotlist_auto_state
from .offline import migrate_offline_seen_columns, migrate_pending_offline_dup_columns
from .share_map import backfill_share_content_hash, ensure_share_map_columns, rebuild_share_tmdb_map_if_needed

MigrationFn = Callable[[Any], None]

MIGRATION_REGISTRY: dict[str, tuple[MigrationFn, ...]] = {
    "share_map": (ensure_share_map_columns, backfill_share_content_hash, rebuild_share_tmdb_map_if_needed),
    "offline": (migrate_offline_seen_columns, migrate_pending_offline_dup_columns),
    "hotlist": (migrate_hotlist_auto_state,),
    "failed_updates": (migrate_failed_update_columns,),
}
