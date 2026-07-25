from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable, Protocol

from services.netdisk_rapid.models import RangeReader, RapidUploadResult


@dataclass(frozen=True)
class UploadFallbackPolicy:
    enabled: bool
    max_bytes: int

    def can_upload(self, size: int) -> bool:
        if not isinstance(size, int) or isinstance(size, bool):
            return False
        return self.enabled and 0 <= size <= self.max_bytes


class UploadFallback(Protocol):
    async def upload(
        self,
        source_identity: str,
        reader: RangeReader | None,
        target_cid: str,
        *,
        file_name: str | None = None,
        file_size: int | None = None,
        file_sha1: str | None = None,
        target_type: str | None = None,
        progress_sink: Callable[[int, int], Awaitable[None] | None] | None = None,
    ) -> RapidUploadResult:
        """Upload source bytes when rapid transfer misses and policy allows it."""


class DisabledUploadFallback:
    async def upload(
        self,
        source_identity: str,
        reader: RangeReader | None,
        target_cid: str,
        *,
        file_name: str | None = None,
        file_size: int | None = None,
        file_sha1: str | None = None,
        target_type: str | None = None,
        progress_sink: Callable[[int, int], Awaitable[None] | None] | None = None,
    ) -> RapidUploadResult:
        return RapidUploadResult(False, None, None, False, "UPLOAD_FALLBACK_DISABLED", "rapid_then_upload is disabled")
