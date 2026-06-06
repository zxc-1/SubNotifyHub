from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest


def _reset_dedup_singletons(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DEDUP_DATA_DIR", str(tmp_path / "dedup"))
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(tmp_path / "fallback"))

    from core.data_paths import clear_data_path_cache
    from services.dedup.services import notifier, whitelist
    from services.dedup.stores import config_store

    clear_data_path_cache()
    config_store._config_store = None
    whitelist._whitelist_manager = None
    notifier._notifier = None


@pytest.fixture(autouse=True)
def _isolate_dedup_singletons(monkeypatch, tmp_path: Path):
    _reset_dedup_singletons(monkeypatch, tmp_path)
    yield
    _reset_dedup_singletons(monkeypatch, tmp_path)


def test_default_whitelist_manager_persists_to_dedup_data_dir(monkeypatch, tmp_path: Path) -> None:
    from services.dedup.services import whitelist
    from services.dedup.stores import config_store

    async def _exercise() -> None:
        manager = whitelist.get_whitelist_manager()
        item = await manager.add_file("file-1", "/tmp/movie-a.mkv", "unit")
        assert item.path == "/tmp/movie-a.mkv"

        whitelist._whitelist_manager = None
        config_store._config_store = None
        reloaded = whitelist.get_whitelist_manager()
        data = await reloaded.list_all()
        assert [entry.path for entry in data.items] == ["/tmp/movie-a.mkv"]

    asyncio.run(_exercise())

    stored = tmp_path / "dedup" / "dedup_whitelist.json"
    assert stored.exists()
    payload = json.loads(stored.read_text(encoding="utf-8"))
    assert payload["items"][0]["path"] == "/tmp/movie-a.mkv"


def test_default_dedup_notifier_persists_to_dedup_data_dir(monkeypatch, tmp_path: Path) -> None:
    from services.dedup.services import notifier

    async def _exercise() -> None:
        service = notifier.get_dedup_notifier()
        await service.update_config(
            notifier.NotifyConfig(
                enabled=False,
                on_scan_complete=False,
                on_clean_complete=True,
                on_duplicate_detected=False,
                on_error=True,
            )
        )

        notifier._notifier = None
        reloaded = notifier.get_dedup_notifier()
        config = await reloaded.get_config()
        assert config.enabled is False
        assert config.on_scan_complete is False
        assert config.on_duplicate_detected is False

    asyncio.run(_exercise())

    stored = tmp_path / "dedup" / "dedup_notify_config.json"
    assert stored.exists()
    payload = json.loads(stored.read_text(encoding="utf-8"))
    assert payload["enabled"] is False
    assert payload["on_scan_complete"] is False


def test_whitelist_manager_reports_persistence_failure() -> None:
    from services.dedup.services.whitelist import WhitelistManager

    class BrokenStore:
        async def get_raw(self, _key: str) -> None:
            return None

        async def set_raw(self, _key: str, _value: str) -> None:
            raise OSError("disk full")

    async def _exercise() -> None:
        manager = WhitelistManager(BrokenStore())
        with pytest.raises(OSError, match="disk full"):
            await manager.add_file("file-1", "/tmp/movie-a.mkv", "unit")
        data = await manager.list_all()
        assert data.items == []

    asyncio.run(_exercise())


def test_dedup_notifier_reports_persistence_failure(tmp_path: Path) -> None:
    from services.dedup.services.notifier import DedupNotifier, NotifyConfig

    async def _exercise() -> None:
        service = DedupNotifier(config_path=str(tmp_path))
        with pytest.raises(IsADirectoryError):
            await service.update_config(NotifyConfig(enabled=False))
        config = await service.get_config()
        assert config.enabled is True

    asyncio.run(_exercise())
