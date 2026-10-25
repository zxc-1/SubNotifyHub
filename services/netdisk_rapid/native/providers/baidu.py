from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urljoin

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.range_reader import HttpRangeReader

from .baidu_wire import BaiduWireClient
from .generic import _allowed_download_host, _GenericContentHandle
from .managed import CheckpointedTemporaryShareProvider

_DOWNLOAD_HOSTS = {"pcs.baidu.com", ".baidupcs.com", ".bcebos.com"}


class _BaiduRangeReader(HttpRangeReader):
    def __init__(self, url: str, *, client: Any, size: int, user_agent: str = "netdisk") -> None:
        host = _allowed_download_host(url, _DOWNLOAD_HOSTS)
        super().__init__(url, {"User-Agent": user_agent}, client=client, allowed_hosts={host})
        self.size = size

    async def read_range(self, offset: int, length: int) -> bytes:
        if (
            not isinstance(offset, int)
            or not isinstance(length, int)
            or isinstance(offset, bool)
            or isinstance(length, bool)
            or offset < 0
            or length < 0
            or offset + length > self.size
        ):
            raise NetdiskRapidError("SOURCE_RANGE_INVALID", "baidu range exceeds source size")
        if length == 0:
            return b""
        url = self.url
        visited: set[str] = set()
        headers = {**self.headers, "Range": f"bytes={offset}-{offset + length - 1}", "Cookie": "", "Authorization": ""}
        for hop in range(4):
            host = _allowed_download_host(url, _DOWNLOAD_HOSTS)
            if url in visited:
                raise NetdiskRapidError("SOURCE_RANGE_UNAVAILABLE", "baidu download redirect cycle")
            visited.add(url)
            response = await maybe_await(self.client.get(url, headers=headers, auth=None, follow_redirects=False))
            if _allowed_download_host(str(getattr(response, "url", url)), _DOWNLOAD_HOSTS) != host:
                raise NetdiskRapidError("SOURCE_URL_BLOCKED", "baidu download followed an unexpected redirect")
            self.last_status_code = response.status_code
            self.last_headers = {str(key): str(value) for key, value in dict(response.headers).items()}
            if response.status_code in {301, 302, 303, 307, 308}:
                location = self.last_headers.get("Location") or self.last_headers.get("location")
                if not location or hop == 3:
                    raise NetdiskRapidError("SOURCE_RANGE_UNAVAILABLE", "baidu download redirect limit exceeded")
                url = urljoin(url, location)
                _allowed_download_host(url, _DOWNLOAD_HOSTS)
                continue
            self._raise_for_status(response.status_code)
            content = bytes(response.content)
            self._validate_content_range(offset, length, content)
            content_range = self.last_headers.get("Content-Range") or self.last_headers.get("content-range") or ""
            if content_range.rsplit("/", 1)[-1] != str(self.size):
                raise NetdiskRapidError("SOURCE_CONTENT_RANGE_INVALID", "baidu source size changed")
            await maybe_await(response.raise_for_status())
            self.url = url
            return content
        raise NetdiskRapidError("SOURCE_RANGE_UNAVAILABLE", "baidu download redirect limit exceeded")


class _BaiduContentHandle(_GenericContentHandle):
    def __init__(self, *, url: str, headers: Mapping[str, str], size: int, http_client: Any, allowed_hosts: set[str]) -> None:
        # Download URLs carry their own authorization; account headers stay at the API boundary.
        self.size = size
        self.supports_range = True
        self._reader = _BaiduRangeReader(url, client=http_client, size=size, user_agent=headers.get("User-Agent", "netdisk"))


class BaiduNativeSourceProvider(CheckpointedTemporaryShareProvider):
    direct_download_first = True
    provider_id = "baidu"
    historical_provider_id = "baidu_share"
    display_name = "百度网盘"
    allowed_download_hosts = tuple(sorted(_DOWNLOAD_HOSTS))
    content_handle_class = _BaiduContentHandle
    root_endpoint = "https://pan.baidu.com/share/list"
    list_endpoint = "https://pan.baidu.com/share/list"
    resolve_endpoint = "https://pan.baidu.com/api/filemetas"
    download_endpoint = "https://pan.baidu.com/api/download"
    source_client_class = BaiduWireClient


__all__ = ["BaiduNativeSourceProvider"]
