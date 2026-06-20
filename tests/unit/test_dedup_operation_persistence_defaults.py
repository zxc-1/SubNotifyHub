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
    from services.dedup.stores import config_store, incremental_store

    clear_data_path_cache()
    config_store._config_store = None
    whitelist._whitelist_manager = None
    notifier._notifier = None
    incremental_store._incremental_store = None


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


def test_default_incremental_store_persists_across_singleton_reset() -> None:
    from services.dedup.stores import incremental_store
    from services.dedup.stores.incremental_store import get_incremental_store

    async def _exercise() -> None:
        scan_time = "2026-01-02T03:04:05"
        first = get_incremental_store()
        await first.update_scan_state(
            target="115",
            task_id="task-1",
            files=[{"file_id": "file-1", "path": "/tmp/movie-a.mkv", "size": 123}],
            scan_time=scan_time,
        )

        incremental_store._incremental_store = None
        reloaded = get_incremental_store()

        assert await reloaded.get_last_scan_time("115") == scan_time

    asyncio.run(_exercise())


def test_incremental_store_reports_persistence_failure_without_memory_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from services.dedup.stores.incremental_store import IncrementalStore

    storage_path = tmp_path / "incremental.json"
    original_write_text = Path.write_text

    def fail_incremental_write(self: Path, *args: object, **kwargs: object) -> int:
        if self == storage_path:
            raise OSError("disk full")
        return original_write_text(self, *args, **kwargs)

    async def _exercise() -> None:
        store = IncrementalStore(str(storage_path))
        monkeypatch.setattr(Path, "write_text", fail_incremental_write)

        with pytest.raises(OSError, match="disk full"):
            await store.update_scan_state(
                target="115",
                task_id="task-1",
                files=[{"file_id": "file-1", "path": "/tmp/movie-a.mkv", "size": 123}],
                scan_time="2026-01-02T03:04:05",
            )

        assert not storage_path.exists()
        assert await store.get_scan_state("115") is None

    asyncio.run(_exercise())


def test_incremental_store_mutators_roll_back_memory_when_save_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from services.dedup.stores.incremental_store import IncrementalStore

    async def fail_save() -> None:
        raise OSError("disk full")

    async def _seed(store: IncrementalStore, target: str) -> None:
        await store.update_scan_state(
            target=target,
            task_id=f"{target}-task",
            files=[{"file_id": "file-1", "path": f"/tmp/{target}.mkv", "size": 123}],
            scan_time="2026-01-02T03:04:05",
        )

    async def _exercise() -> None:
        mark_store = IncrementalStore(str(tmp_path / "mark.json"))
        await _seed(mark_store, "mark")
        monkeypatch.setattr(mark_store, "_save", fail_save)
        with pytest.raises(OSError, match="disk full"):
            await mark_store.mark_file_status("mark", "file-1", "deleted")
        mark_state = await mark_store.get_scan_state("mark")
        assert mark_state is not None
        assert mark_state.file_states["file-1"].status == "existing"

        clear_store = IncrementalStore(str(tmp_path / "clear.json"))
        await _seed(clear_store, "clear")
        monkeypatch.setattr(clear_store, "_save", fail_save)
        with pytest.raises(OSError, match="disk full"):
            await clear_store.clear_state("clear")
        assert await clear_store.get_scan_state("clear") is not None

        clear_all_store = IncrementalStore(str(tmp_path / "clear_all.json"))
        await _seed(clear_all_store, "one")
        await _seed(clear_all_store, "two")
        monkeypatch.setattr(clear_all_store, "_save", fail_save)
        with pytest.raises(OSError, match="disk full"):
            await clear_all_store.clear_all()
        assert await clear_all_store.get_scan_state("one") is not None
        assert await clear_all_store.get_scan_state("two") is not None

    asyncio.run(_exercise())


def test_incremental_store_rejects_corrupt_persisted_state_and_can_retry(tmp_path: Path) -> None:
    from services.dedup.stores.incremental_store import IncrementalStore

    storage_path = tmp_path / "incremental.json"
    storage_path.write_text("{broken", encoding="utf-8")
    store = IncrementalStore(str(storage_path))

    async def _exercise() -> None:
        with pytest.raises(json.JSONDecodeError):
            await store.get_last_scan_time("115")

        scan_time = "2026-01-02T03:04:05"
        storage_path.write_text(
            json.dumps(
                {
                    "115": {
                        "target": "115",
                        "last_scan_time": scan_time,
                        "last_scan_task_id": "task-1",
                        "total_files": 0,
                        "file_states": {},
                    }
                }
            ),
            encoding="utf-8",
        )

        assert await store.get_last_scan_time("115") == scan_time

    asyncio.run(_exercise())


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
    from services.dedup.services.errors import NotifyConfigLoadError, NotifyPersistenceError
    from services.dedup.services.notifier import DedupNotifier, NotifyConfig

    async def _exercise() -> None:
        service = DedupNotifier(config_path=str(tmp_path))
        with pytest.raises(NotifyPersistenceError) as exc_info:
            await service.update_config(NotifyConfig(enabled=False))
        assert isinstance(exc_info.value.__cause__, IsADirectoryError)
        with pytest.raises(NotifyConfigLoadError) as load_exc:
            await service.get_config()
        assert isinstance(load_exc.value.__cause__, IsADirectoryError)

    asyncio.run(_exercise())


def test_dedup_notifier_failed_write_preserves_last_good_config_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from services.dedup.services.errors import NotifyPersistenceError
    from services.dedup.services.notifier import DedupNotifier, NotifyConfig

    config_path = tmp_path / "notify.json"
    original_write_text = Path.write_text

    async def _exercise() -> None:
        original = DedupNotifier(config_path=str(config_path))
        await original.update_config(NotifyConfig(enabled=True, on_scan_complete=True))

        def fail_partial_write(self: Path, *args: object, **kwargs: object) -> int:
            if self.parent == tmp_path:
                original_write_text(self, '{"enabled":', encoding="utf-8")
                raise OSError("disk full")
            return original_write_text(self, *args, **kwargs)

        monkeypatch.setattr(Path, "write_text", fail_partial_write)

        service = DedupNotifier(config_path=str(config_path))
        with pytest.raises(NotifyPersistenceError, match="notify config was not persisted"):
            await service.update_config(NotifyConfig(enabled=False, on_scan_complete=False))

        monkeypatch.setattr(Path, "write_text", original_write_text)
        reloaded = DedupNotifier(config_path=str(config_path))
        config = await reloaded.get_config()
        assert config.enabled is True
        assert config.on_scan_complete is True

    asyncio.run(_exercise())
