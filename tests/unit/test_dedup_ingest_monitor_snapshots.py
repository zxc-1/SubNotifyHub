from __future__ import annotations

import pytest

from services.dedup.models import MonitorConfig
from services.dedup.services.ingest_monitor import IngestMonitor


@pytest.mark.asyncio
async def test_ingest_monitor_public_reads_return_isolated_snapshots() -> None:
    monitor = IngestMonitor()

    config = MonitorConfig(enabled=True, strategy="merge", score_threshold=0.9)
    await monitor.update_config(config)
    config.strategy = "notify"
    config.score_threshold = 0.1

    stored_config = await monitor.get_config()
    assert stored_config.strategy == "merge"
    assert stored_config.score_threshold == 0.9

    stored_config.enabled = False
    stored_config.strategy = "pending"

    fresh_config = await monitor.get_config()
    assert fresh_config.enabled is True
    assert fresh_config.strategy == "merge"

    monitor._config.enabled = True
    await monitor.on_media_added(
        {
            "Event": "library.new",
            "ItemId": "seed-1",
            "ItemName": "SSIS-321.mkv",
            "ItemPath": "/library/existing.mkv",
            "ItemSize": 100,
            "ProviderIds": {"Tmdb": "SSIS-321"},
        }
    )
    await monitor.on_media_added(
        {
            "Event": "library.new",
            "ItemId": "dup-1",
            "ItemName": "SSIS-321.mkv",
            "ItemPath": "/library/new.mkv",
            "ItemSize": 120,
            "ProviderIds": {"Tmdb": "SSIS-321"},
        }
    )

    logs = await monitor.get_logs()
    assert logs, "expected detection logs"

    logs[0].result = "ignored"
    logs[0].file_path = "/tampered/path.mkv"

    fresh_logs = await monitor.get_logs()
    assert fresh_logs[0].result != "ignored"
    assert fresh_logs[0].file_path == "/library/new.mkv"
