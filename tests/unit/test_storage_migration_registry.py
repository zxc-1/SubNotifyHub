from tg_bot.storage.migrations import MIGRATION_REGISTRY


def test_storage_migration_registry_has_domain_keys() -> None:
    assert set(MIGRATION_REGISTRY) >= {"share_map", "offline", "hotlist", "failed_updates"}


def test_schema_module_imports_share_map_migrations() -> None:
    from pathlib import Path

    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")
    assert "from tg_bot.storage.migrations.share_map import" in text
    assert "SHARE_MAP_COLUMN_MIGRATIONS" not in text


def test_schema_module_imports_offline_migrations() -> None:
    from pathlib import Path

    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")
    assert "from tg_bot.storage.migrations.offline import" in text
    assert "def _migrate_offline_seen_columns" not in text
    assert "def _migrate_pending_offline_dup_columns" not in text


def test_schema_module_imports_hotlist_migrations() -> None:
    from pathlib import Path

    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")
    assert "from tg_bot.storage.migrations.hotlist import" in text
    assert "HOTLIST_AUTO_STATE_BACKFILL" not in text
    assert "def _migrate_hotlist_auto_state" not in text


def test_schema_module_imports_failed_update_migrations() -> None:
    from pathlib import Path

    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")
    assert "from tg_bot.storage.migrations.failed_updates import" in text
    assert "def _migrate_failed_update_columns" not in text


def test_schema_module_only_wires_migration_registry() -> None:
    from pathlib import Path

    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")
    assert "ensure_migration_markers" in text
    assert "for migration_group in MIGRATION_REGISTRY.values()" in text
    assert "for migration in migration_group" in text
