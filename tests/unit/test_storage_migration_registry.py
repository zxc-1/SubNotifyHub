from pathlib import Path

from tg_bot.storage.migrations import MIGRATION_REGISTRY


def test_storage_migration_registry_has_domain_keys() -> None:
    assert set(MIGRATION_REGISTRY) >= {"share_map", "offline", "hotlist", "failed_updates"}


def test_storage_migration_registry_points_to_domain_owners() -> None:
    modules_by_domain = {
        domain: tuple(migration.__module__ for migration in migrations)
        for domain, migrations in MIGRATION_REGISTRY.items()
    }

    assert modules_by_domain["share_map"] == (
        "tg_bot.storage.migrations.share_map",
        "tg_bot.storage.migrations.share_map",
        "tg_bot.storage.migrations.share_map",
    )
    assert modules_by_domain["offline"] == (
        "tg_bot.storage.migrations.offline",
        "tg_bot.storage.migrations.offline",
        "tg_bot.storage.migrations.offline",
    )
    assert modules_by_domain["hotlist"] == ("tg_bot.storage.migrations.hotlist",)
    assert modules_by_domain["failed_updates"] == ("tg_bot.storage.migrations.failed_updates",)


def test_schema_module_only_wires_migration_registry() -> None:
    text = Path("tg_bot/storage/schema.py").read_text(encoding="utf-8")

    assert "from tg_bot.storage.migrations import MIGRATION_REGISTRY" in text
    assert "for migration_group in MIGRATION_REGISTRY.values()" in text
    assert "from tg_bot.storage.migrations.share_map import" not in text
    assert "from tg_bot.storage.migrations.offline import" not in text
    assert "from tg_bot.storage.migrations.hotlist import" not in text
    assert "from tg_bot.storage.migrations.failed_updates import" not in text
    assert "_SHARE_MAP_MIGRATION_EXPORTS" not in text
    assert "_OFFLINE_MIGRATION_EXPORTS" not in text
    assert "_HOTLIST_MIGRATION_EXPORTS" not in text
    assert "_FAILED_UPDATE_MIGRATION_EXPORTS" not in text
