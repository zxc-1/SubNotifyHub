from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .share_map import _backfill_share_content_hash, _rebuild_share_tmdb_map_if_needed, ensure_share_map_columns

MigrationFn = Callable[[Any], None]

MIGRATION_REGISTRY: dict[str, tuple[MigrationFn, ...]] = {
    "share_map": (ensure_share_map_columns, _backfill_share_content_hash, _rebuild_share_tmdb_map_if_needed),
    "offline": (),
    "hotlist": (),
    "failed_updates": (),
}
