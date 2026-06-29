from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.range_reader import HttpRangeReader


@dataclass(frozen=True)
class Pan115DirectLinkClient:
    cookie: str
    http_client: Any

    async def get_download_url(self, pickcode: str) -> str:
        """Return a 115 direct download URL for a pickcode.

        Tries an injected SDK method if the http client exposes one; otherwise
        raises so callers do not silently fall back to a half-built transport.
        The real Android RSA/ECDH transport is deferred to Task 4B.
        """
        from services.netdisk_rapid.errors import NetdiskRapidError

        for name in ("get_download_url_by_pickcode", "download_url_by_pickcode"):
            fn = getattr(self.http_client, name, None)
            if callable(fn):
                url = await maybe_await(fn(pickcode, cookie=self.cookie))
                if isinstance(url, str) and url.strip():
                    return url.strip()
        raise NetdiskRapidError("SOURCE_DIRECT_URL_UNAVAILABLE", "115 direct URL resolver is not configured")


class Pan115PickcodeRangeReader:
    def __init__(self, *, pickcode: str, direct_client: Any, http_client: Any) -> None:
        self.pickcode = pickcode
        self.direct_client = direct_client
        self.http_client = http_client
        self._cached_url: str | None = None

    async def read_range(self, offset: int, length: int) -> bytes:
        url = self._cached_url
        if not url:
            url = await maybe_await(self.direct_client.get_download_url(self.pickcode))
            self._cached_url = url
        reader = HttpRangeReader(url, {}, client=self.http_client)
        return await reader.read_range(offset, length)
