from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RangeReader


@dataclass(frozen=True)
class PreflightResult:
    ok: bool
    range_supported: bool
    status_code: int | None
    error_code: str | None = None


class HttpRangeReader:
    def __init__(self, url: str, headers: dict[str, str] | None = None, *, client: Any) -> None:
        self.url = url
        self.headers = dict(headers or {})
        self.client = client
        self.last_status_code: int | None = None
        self.last_headers: dict[str, str] = {}

    async def read_range(self, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0:
            raise NetdiskRapidError("SOURCE_RANGE_INVALID", "offset and length must be non-negative")
        if length == 0:
            return b""
        headers = dict(self.headers)
        headers["Range"] = f"bytes={offset}-{offset + length - 1}"
        response = await maybe_await(self.client.get(self.url, headers=headers))
        self.last_status_code = response.status_code
        self.last_headers = {str(key): str(value) for key, value in dict(response.headers).items()}
        if response.status_code not in (200, 206):
            raise NetdiskRapidError("SOURCE_RANGE_UNAVAILABLE", f"unexpected status {response.status_code}")
        await maybe_await(response.raise_for_status())
        return bytes(response.content)


class PreflightDownload:
    async def check(self, reader: RangeReader | None) -> PreflightResult:
        if reader is None:
            return PreflightResult(False, False, None, "SOURCE_RANGE_UNAVAILABLE")
        try:
            await reader.read_range(0, 1)
        except NetdiskRapidError as exc:
            status_code = getattr(reader, "last_status_code", None)
            return PreflightResult(False, False, status_code, exc.code)
        status_code = getattr(reader, "last_status_code", None)
        headers = getattr(reader, "last_headers", {})
        if status_code is None:
            return PreflightResult(True, True, None)
        content_length = str(headers.get("Content-Length") or "")
        if status_code == 206:
            if not headers.get("Content-Range") or not content_length:
                return PreflightResult(False, False, status_code, "SOURCE_PREFLIGHT_FAILED")
            return PreflightResult(True, True, status_code)
        if status_code == 200 and content_length:
            return PreflightResult(True, False, status_code)
        return PreflightResult(False, False, status_code, "SOURCE_PREFLIGHT_FAILED")
