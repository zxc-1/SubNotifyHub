"""SQLite schema facade for tg_bot."""

from __future__ import annotations

from .schema_layout import CORE_INDEX_STATEMENTS, CORE_TABLE_STATEMENTS, PENDING_CHOICE_COLUMN_MIGRATIONS
from .schema_runtime import (
    _can_skip_init,
    _ensure_columns,
    _table_columns,
    ensure_core_tables,
    ensure_indexes,
    ensure_migration_markers,
    ensure_optional_columns,
    init_db,
)

__all__ = [
    "CORE_INDEX_STATEMENTS",
    "CORE_TABLE_STATEMENTS",
    "PENDING_CHOICE_COLUMN_MIGRATIONS",
    "_can_skip_init",
    "_ensure_columns",
    "_table_columns",
    "ensure_core_tables",
    "ensure_indexes",
    "ensure_migration_markers",
    "ensure_optional_columns",
    "init_db",
]
