from __future__ import annotations

from typing import Protocol

from services.netdisk_rapid.models import RangeReader, RapidUploadRequest, RapidUploadResult


class RapidTargetStrategy(Protocol):
    async def rapid_upload(self, request: RapidUploadRequest, range_reader: RangeReader | None) -> RapidUploadResult:
        """Attempt target-side rapid upload."""
