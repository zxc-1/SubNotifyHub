from tg_bot.storage import schema
from tg_bot.storage.migrations import MIGRATION_REGISTRY


def test_storage_migration_registry_has_domain_keys() -> None:
    assert set(MIGRATION_REGISTRY) >= {"share_map", "offline", "hotlist", "failed_updates"}


def test_schema_module_imports_share_map_migrations() -> None:
    from pathlib import Path

    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")

    assert "from tg_bot.storage.migrations.share_map import" in text
    assert "SHARE_MAP_COLUMN_MIGRATIONS" not in text
    assert schema._backfill_share_content_hash.__module__ == "tg_bot.storage.migrations.share_map"


def test_schema_module_imports_offline_migrations() -> None:
    from pathlib import Path

    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")

    assert "from tg_bot.storage.migrations.offline import" in text
    assert "def _migrate_offline_seen_columns" not in text
    assert "def _migrate_pending_offline_dup_columns" not in text
    assert schema._migrate_offline_seen_columns.__module__ == "tg_bot.storage.migrations.offline"
    assert schema._migrate_pending_offline_dup_columns.__module__ == "tg_bot.storage.migrations.offline"


def test_schema_module_imports_hotlist_migrations() -> None:
    from pathlib import Path

    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")

    assert "from tg_bot.storage.migrations.hotlist import" in text
    assert "HOTLIST_AUTO_STATE_BACKFILL" not in text
    assert "def _migrate_hotlist_auto_state" not in text
    assert schema._migrate_hotlist_auto_state.__module__ == "tg_bot.storage.migrations.hotlist"


def test_schema_module_imports_failed_update_migrations() -> None:
    from pathlib import Path

    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")

    assert "from tg_bot.storage.migrations.failed_updates import" in text
    assert "def _migrate_failed_update_columns" not in text
    assert schema._migrate_failed_update_columns.__module__ == "tg_bot.storage.migrations.failed_updates"
