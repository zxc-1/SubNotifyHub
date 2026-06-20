from __future__ import annotations

import pytest

from services.dedup.models import MonitorConfig
from services.dedup.services.ingest_monitor import IngestMonitor


@pytest.mark.asyncio
async def test_ingest_monitor_accepts_flat_emby_payload_for_known_file_tracking() -> None:
    monitor = IngestMonitor()
    monitor._config = MonitorConfig(enabled=True, strategy="notify")

    match = await monitor.on_media_added(
        {
            "Event": "library.new",
            "ItemId": "flat-1",
            "ItemName": "Flat Movie",
            "ItemPath": "/library/flat/movie.mkv",
            "ItemSize": 123,
            "ProviderIds": {"Tmdb": "tt-flat"},
        }
    )

    assert match is None
    assert "tt-flat" in monitor._known_files
    known = monitor._known_files["tt-flat"]
    assert known.file_id == "flat-1"
    assert known.name == "Flat Movie"
    assert known.path == "/library/flat/movie.mkv"
    assert known.size == 123


@pytest.mark.asyncio
async def test_ingest_monitor_tolerates_non_numeric_flat_payload_size() -> None:
    monitor = IngestMonitor()
    monitor._config = MonitorConfig(enabled=True, strategy="notify")

    match = await monitor.on_media_added(
        {
            "Event": "library.new",
            "ItemId": "flat-bad-size",
            "ItemName": "Flat Movie Bad Size",
            "ItemPath": "/library/flat/bad-size.mkv",
            "ItemSize": "not-a-number",
            "ProviderIds": {"Tmdb": "tt-flat-bad-size"},
        }
    )

    assert match is None
    assert "tt-flat-bad-size" in monitor._known_files
    known = monitor._known_files["tt-flat-bad-size"]
    assert known.file_id == "flat-bad-size"
    assert known.path == "/library/flat/bad-size.mkv"
    assert known.size == 0
