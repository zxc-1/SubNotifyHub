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
