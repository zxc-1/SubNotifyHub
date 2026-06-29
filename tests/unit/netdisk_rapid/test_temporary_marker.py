from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.temporary_marker import InMemoryTemporaryMarker


@pytest.mark.asyncio
async def test_marker_prevents_reverse_transfer_until_expired():
    marker = InMemoryTemporaryMarker()
    now = datetime(2026, 1, 1, tzinfo=UTC)

    await marker.mark("rapid_temp_file", "guangya", "file-1", now + timedelta(minutes=15))

    assert await marker.is_marked("rapid_temp_file", "guangya", "file-1", now) is True
    assert await marker.is_marked("rapid_temp_file", "guangya", "file-1", now + timedelta(minutes=16)) is False
