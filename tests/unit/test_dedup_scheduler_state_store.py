from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from services.dedup.services.scheduler import DedupScheduler, ScheduleConfig, ScheduleStatus
from services.dedup.stores.config_store import ConfigStore


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


class RecordingStore:
    def __init__(self) -> None:
        self.values: dict[str, dict[str, Any]] = {}
        self.set_calls: list[str] = []

    async def get_json(self, key: str) -> dict[str, Any] | None:
        return self.values.get(key)

    async def set_json(self, key: str, value: dict[str, Any]) -> None:
        self.set_calls.append(key)
        self.values[key] = value


def test_scheduler_update_config_writes_single_schedule_state_key() -> None:
    async def _go() -> None:
        store = RecordingStore()
        scheduler = DedupScheduler(config_store=store)

        ok = await scheduler.update_config(
            ScheduleConfig(
                enabled=False,
                schedule_type="cron",
                cron_expression="*/10 * * * *",
                scan_target="emby",
                use_incremental=False,
            )
        )

        assert ok is True
        assert store.set_calls == ["schedule_state"]
        assert set(store.values["schedule_state"]) == {"version", "config", "status", "updated_at"}
        assert store.values["schedule_state"]["version"] == 1
        assert store.values["schedule_state"]["config"]["scan_target"] == "emby"
        assert store.values["schedule_state"]["status"]["enabled"] is False

    _run(_go())


def test_scheduler_loads_schedule_state_before_legacy_keys(tmp_path: Path) -> None:
    async def _go() -> None:
        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))
        await store.set_json(
            "schedule_config",
            ScheduleConfig(enabled=True, scan_target="all", use_incremental=True).to_dict(),
        )
        await store.set_json(
            "schedule_state",
            {
                "version": 1,
                "config": ScheduleConfig(
                    enabled=True,
                    schedule_type="cron",
                    cron_expression="0 0 1 1 *",
                    scan_target="emby",
                    use_incremental=False,
                ).to_dict(),
                "status": ScheduleStatus(enabled=True, total_runs=3).to_dict(),
                "updated_at": "2026-05-05T00:00:00",
            },
        )

        scheduler = DedupScheduler(config_store=store)
        loaded = await scheduler.get_config()
        status = await scheduler.get_status()

        assert loaded.scan_target == "emby"
        assert loaded.use_incremental is False
        assert status.total_runs == 3

    _run(_go())


def test_scheduler_migrates_legacy_schedule_keys_to_state(tmp_path: Path) -> None:
    async def _go() -> None:
        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))
        await store.set_json(
            "schedule_config",
            ScheduleConfig(
                enabled=True,
                schedule_type="cron",
                cron_expression="*/5 * * * *",
                scan_target="115",
            ).to_dict(),
        )
        await store.set_json("schedule_status", ScheduleStatus(enabled=True, total_runs=7).to_dict())

        scheduler = DedupScheduler(config_store=store)
        loaded = await scheduler.get_config()

        assert loaded.scan_target == "115"
        migrated = await store.get_json("schedule_state")
        assert migrated is not None
        assert migrated["version"] == 1
        assert migrated["config"]["scan_target"] == "115"
        assert migrated["status"]["total_runs"] == 7

    _run(_go())


def test_scheduler_load_resets_stale_running_state_from_previous_process(tmp_path: Path) -> None:
    async def _go() -> None:
        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))
        await store.set_json(
            "schedule_state",
            {
                "version": 1,
                "config": ScheduleConfig(enabled=True, schedule_type="interval", interval_hours=1).to_dict(),
                "status": ScheduleStatus(enabled=True, running=True, total_runs=1).to_dict(),
                "updated_at": "2026-05-05T00:00:00",
            },
        )

        scheduler = DedupScheduler(config_store=store)
        status = await scheduler.get_status()

        assert status.running is False
        assert await scheduler.trigger_now() is not None
        await scheduler.stop()

    _run(_go())
