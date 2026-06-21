from __future__ import annotations

import pytest

from services.dedup.services.notifier import DedupNotifier, NotifyConfig


@pytest.mark.asyncio
async def test_dedup_notifier_config_api_returns_isolated_snapshots(tmp_path) -> None:
    notifier = DedupNotifier(config_path=str(tmp_path / "notify.json"))
    config = NotifyConfig(
        enabled=False,
        on_scan_complete=False,
        on_clean_complete=True,
        on_duplicate_detected=False,
        on_error=True,
        quiet_hours_start=1,
        quiet_hours_end=7,
    )

    await notifier.update_config(config)

    config.enabled = True
    config.quiet_hours_start = 22

    stored = await notifier.get_config()
    assert stored.enabled is False
    assert stored.quiet_hours_start == 1

    stored.on_error = False
    stored.quiet_hours_end = 23

    fresh = await notifier.get_config()
    assert fresh.on_error is True
    assert fresh.quiet_hours_end == 7
