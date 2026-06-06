from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from services.dedup.services.scheduler import DedupScheduler, ScheduleConfig, get_scheduler, reset_scheduler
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


def test_scheduler_trigger_without_scan_callback_does_not_mark_success() -> None:
    async def _go() -> None:
        scheduler = DedupScheduler()

        task_id = await scheduler.trigger_now()
        assert task_id is not None
        assert scheduler._running_task is not None
        await asyncio.wait_for(scheduler._running_task, timeout=1)

        status = await scheduler.get_status()
        assert status.successful_runs == 0
        assert status.failed_runs == 1
        assert status.last_run_result == "failed"
        assert status.last_run_task_id is None

        await scheduler.stop()

    _run(_go())


def test_get_scheduler_backfills_missing_callbacks() -> None:
    async def scan_callback(**kwargs: Any) -> str:
        return "scan-task"

    reset_scheduler()
    try:
        first = get_scheduler()
        second = get_scheduler(scan_callback=scan_callback)

        assert first is second
        assert second._scan_callback is scan_callback
    finally:
        reset_scheduler()


def test_get_scheduler_does_not_overwrite_existing_callbacks() -> None:
    async def first_scan_callback(**kwargs: Any) -> str:
        return "first-scan-task"

    async def second_scan_callback(**kwargs: Any) -> str:
        return "second-scan-task"

    reset_scheduler()
    try:
        scheduler = get_scheduler(scan_callback=first_scan_callback)
        same = get_scheduler(scan_callback=second_scan_callback)

        assert same is scheduler
        assert same._scan_callback is first_scan_callback
    finally:
        reset_scheduler()


def test_interval_first_next_run_matches_should_run() -> None:
    async def _go() -> None:
        scheduler = DedupScheduler()
        try:
            await scheduler.update_config(
                ScheduleConfig(
                    enabled=True,
                    schedule_type="interval",
                    interval_hours=1,
                )
            )

            assert scheduler._status.next_run_time is not None
            assert scheduler._should_run() is False

            scheduler._status.next_run_time = (datetime.now() - timedelta(seconds=1)).isoformat()
            assert scheduler._should_run() is True
        finally:
            await scheduler.stop()

    _run(_go())


def test_interval_status_read_does_not_postpone_overdue_run() -> None:
    async def _go() -> None:
        scheduler = DedupScheduler()
        try:
            await scheduler.update_config(
                ScheduleConfig(
                    enabled=True,
                    schedule_type="interval",
                    interval_hours=1,
                )
            )
            last_run = datetime.now().replace(microsecond=0) - timedelta(hours=2)
            scheduler._status.last_run_time = last_run.isoformat()
            scheduler._status.next_run_time = (last_run + timedelta(hours=1)).isoformat()

            status = await scheduler.get_status()
            assert status.next_run_time is not None
            assert datetime.fromisoformat(status.next_run_time) <= datetime.now()
            assert scheduler._should_run() is True

            status = await scheduler.get_status()
            assert status.next_run_time is not None
            assert datetime.fromisoformat(status.next_run_time) <= datetime.now()
            assert scheduler._should_run() is True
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
