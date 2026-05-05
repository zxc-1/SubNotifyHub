from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from services.dedup.services.scheduler import DedupScheduler, ScheduleConfig
from services.dedup.stores.config_store import ConfigStore


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def test_scheduler_start_loads_persisted_enabled_config(tmp_path: Path) -> None:
    async def _go() -> None:
        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))
        await store.set_json(
            "schedule_state",
            {
                "version": 1,
                "config": ScheduleConfig(
                    enabled=True,
                    schedule_type="cron",
                    cron_expression="0 0 1 1 *",
                ).to_dict(),
                "status": {},
                "updated_at": "2026-05-05T00:00:00",
            },
        )

        scheduler = DedupScheduler(config_store=store)
        await scheduler.start()
        await asyncio.sleep(0)

        try:
            assert scheduler._scheduler_task is not None
            assert not scheduler._scheduler_task.done()
        finally:
            await scheduler.stop()

    _run(_go())


def test_scheduler_trigger_now_loads_persisted_scan_options(tmp_path: Path) -> None:
    async def _go() -> None:
        seen: dict[str, Any] = {}
        started = asyncio.Event()

        async def scan_callback(**kwargs: Any) -> str:
            seen.update(kwargs)
            started.set()
            return "scan-task"

        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))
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
                "status": {},
                "updated_at": "2026-05-05T00:00:00",
            },
        )

        scheduler = DedupScheduler(scan_callback=scan_callback, config_store=store)
        task_id = await scheduler.trigger_now()
        assert task_id is not None

        try:
            await asyncio.wait_for(started.wait(), timeout=1)
            assert seen == {"target": "emby", "incremental": False}
        finally:
            await scheduler.stop()

    _run(_go())


def test_scheduler_update_config_starts_and_stops_loop() -> None:
    async def _go() -> None:
        scheduler = DedupScheduler()
        enabled = ScheduleConfig(
            enabled=True,
            schedule_type="cron",
            cron_expression="0 0 1 1 *",
        )

        assert await scheduler.update_config(enabled) is True
        await asyncio.sleep(0)
        assert scheduler._scheduler_task is not None
        assert not scheduler._scheduler_task.done()

        disabled = ScheduleConfig(enabled=False, schedule_type="interval")
        assert await scheduler.update_config(disabled) is True
        await asyncio.sleep(0)
        assert scheduler._scheduler_task is None or scheduler._scheduler_task.done()

        await scheduler.stop()

    _run(_go())
