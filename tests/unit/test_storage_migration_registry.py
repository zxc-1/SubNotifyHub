from pathlib import Path

import pytest

import tg_bot.storage.schema_runtime as schema_runtime
from tg_bot.storage.migrations import MIGRATION_REGISTRY


def test_storage_migration_registry_has_domain_keys() -> None:
    assert set(MIGRATION_REGISTRY) >= {"share_map", "offline", "hotlist", "failed_updates"}


def test_storage_migration_registry_points_to_domain_owners() -> None:
    modules_by_domain = {domain: tuple(migration.__module__ for migration in migrations) for domain, migrations in MIGRATION_REGISTRY.items()}

    for domain, modules in modules_by_domain.items():
        expected_owner_module = f"tg_bot.storage.migrations.{domain}"
        assert all(module == expected_owner_module for module in modules), f"migration domain {domain!r} must be owned by {expected_owner_module}"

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
    assert modules_by_domain["hotlist"] == (
        "tg_bot.storage.migrations.hotlist",
        "tg_bot.storage.migrations.hotlist",
    )
    assert modules_by_domain["failed_updates"] == ("tg_bot.storage.migrations.failed_updates",)


def test_schema_module_only_wires_migration_registry() -> None:
    text = Path("tg_bot/storage/schema_runtime.py").read_text(encoding="utf-8")

    assert "from tg_bot.storage.migrations import MIGRATION_REGISTRY" in text
    assert "for migration_group_name, migration_group in MIGRATION_REGISTRY.items()" in text
    assert "from tg_bot.storage.migrations.share_map import" not in text
    assert "from tg_bot.storage.migrations.offline import" not in text
    assert "from tg_bot.storage.migrations.hotlist import" not in text
    assert "from tg_bot.storage.migrations.failed_updates import" not in text
    assert "_SHARE_MAP_MIGRATION_EXPORTS" not in text
    assert "_OFFLINE_MIGRATION_EXPORTS" not in text
    assert "_HOTLIST_MIGRATION_EXPORTS" not in text
    assert "_FAILED_UPDATE_MIGRATION_EXPORTS" not in text


def test_ensure_migration_markers_reports_group_when_migration_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Recorder:
        def __init__(self) -> None:
            self.events: list[dict[str, object]] = []

        def warn_once(self, message: str, **kwargs: object) -> None:
            self.events.append({"message": message, "kwargs": kwargs})

    def _failing_migration(_conn: object) -> None:
        raise RuntimeError("boom")

    _failing_migration.__module__ = "tg_bot.storage.migrations.share_map"

    recorder = _Recorder()
    monkeypatch.setattr(schema_runtime, "biz", recorder)
    monkeypatch.setattr(schema_runtime, "MIGRATION_REGISTRY", {"share_map": (_failing_migration,)})

    with pytest.raises(RuntimeError, match="boom"):
        schema_runtime.ensure_migration_markers(object())

    assert len(recorder.events) == 1
    assert "迁移执行失败" in str(recorder.events[0]["message"])
    assert recorder.events[0]["kwargs"]["key"] == "tg_schema_migration:share_map:_failing_migration"
    assert recorder.events[0]["kwargs"]["迁移组"] == "share_map"
    assert recorder.events[0]["kwargs"]["迁移函数"] == "_failing_migration"
    assert isinstance(recorder.events[0]["kwargs"]["exc"], RuntimeError)
