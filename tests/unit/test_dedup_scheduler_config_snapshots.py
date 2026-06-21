from __future__ import annotations

import pytest

from services.dedup.services.scheduler import DedupScheduler, ScheduleConfig


@pytest.mark.asyncio
async def test_scheduler_config_api_detaches_mutable_objects_from_caller_state() -> None:
    scheduler = DedupScheduler()
    config = ScheduleConfig(
        enabled=False,
        schedule_type="interval",
        interval_hours=6,
        scan_target="emby",
        use_incremental=False,
        auto_clean=True,
        clean_mode="move",
        notify_on_complete=False,
    )

    assert await scheduler.update_config(config) is True

    config.interval_hours = 1
    config.scan_target = "115"
    config.use_incremental = True

    stored = await scheduler.get_config()
    assert stored.interval_hours == 6
    assert stored.scan_target == "emby"
    assert stored.use_incremental is False

    stored.auto_clean = False
    stored.clean_mode = "trash"

    fresh = await scheduler.get_config()
    assert fresh.auto_clean is True
    assert fresh.clean_mode == "move"
