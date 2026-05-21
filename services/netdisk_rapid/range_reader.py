from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RangeReader

_CONTENT_RANGE_RE = re.compile(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", re.IGNORECASE)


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
        self._raise_for_status(response.status_code)
        content = bytes(response.content)
        self._validate_content_range(offset, length, content)
        await maybe_await(response.raise_for_status())
        return content

    def _raise_for_status(self, status_code: int) -> None:
        if status_code == 206:
            return
        code = {
            401: "SOURCE_LINK_AUTH_FAILED",
            403: "SOURCE_LINK_AUTH_FAILED",
            404: "SOURCE_LINK_NOT_FOUND",
            416: "SOURCE_RANGE_INVALID",
        }.get(status_code)
        if code is None:
            code = "SOURCE_RANGE_UPSTREAM_FAILED" if status_code >= 500 else "SOURCE_RANGE_UNAVAILABLE"
        raise NetdiskRapidError(code, f"unexpected range status {status_code}")

    def _validate_content_range(self, offset: int, length: int, content: bytes) -> None:
        raw = self.last_headers.get("Content-Range") or self.last_headers.get("content-range") or ""
        match = _CONTENT_RANGE_RE.fullmatch(raw.strip())
        if match is None:
            raise NetdiskRapidError("SOURCE_CONTENT_RANGE_INVALID", "missing or invalid Content-Range")
        start = int(match.group(1))
        end = int(match.group(2))
        if start != offset or end != offset + length - 1:
            raise NetdiskRapidError("SOURCE_CONTENT_RANGE_INVALID", "Content-Range does not match requested range")
        expected_len = end - start + 1
        content_len = self.last_headers.get("Content-Length") or self.last_headers.get("content-length")
        if content_len is not None and int(content_len) != expected_len:
            raise NetdiskRapidError("SOURCE_RANGE_LENGTH_MISMATCH", "Content-Length does not match Content-Range")
        if len(content) != expected_len:
            raise NetdiskRapidError("SOURCE_RANGE_LENGTH_MISMATCH", "response body length does not match requested range")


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
        return PreflightResult(True, True, status_code)
