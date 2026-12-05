"""Stream a file from a provider URL with public-address pinning on every hop."""

import asyncio
import re
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

import httpx

from crawler.public_host_guard import guarded_async_client, vetted_address
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import PlaybackTarget

_PROVIDER_DOMAINS = {
    "pan115": ("115.com", "115cdn.com", "115vod.com", "anxia.com"),
    "quark": ("quark.cn",),
    "uc": ("uc.cn",),
    "cloud189": ("189.cn", "cloud189.cn"),
}
_CONDITIONAL = frozenset({"if-range", "if-match", "if-none-match", "if-modified-since", "if-unmodified-since"})
_RANGE = re.compile(r"bytes=(?:\d+-\d*|-\d+)\Z", re.ASCII)
_REDIRECT = {301, 302, 303, 307, 308}
RESPONSE_HEADERS = {"content-type", "content-length", "content-range", "accept-ranges", "last-modified", "etag", "content-encoding"}


def _unavailable() -> MediaWorkflowError:
    return MediaWorkflowError("PLAYBACK_UNAVAILABLE", "无法取得有效的媒体下载响应", retryable=True)


def validate_range(value: str | None) -> None:
    if value is not None and (len(value) > 100 or not _RANGE.fullmatch(value)):
        raise MediaWorkflowError("PLAYBACK_RANGE_INVALID", "仅支持单段字节范围")


def _https_url(raw: str) -> httpx.URL:
    try:
        url = httpx.URL(raw)
        if url.scheme != "https" or not url.host or url.userinfo or url.fragment or any(ord(c) < 32 for c in raw):
            raise _unavailable()
        return url
    except (ValueError, httpx.InvalidURL):
        raise _unavailable() from None


def _origin(url: httpx.URL) -> tuple:
    return url.scheme, url.host, url.port or 443


def _request_headers(target: PlaybackTarget, url: httpx.URL, range_header: str | None, conditional_headers: Mapping[str, str]) -> tuple[dict, dict]:
    """Build the outgoing headers; provider credentials are only sent to the provider's own HTTPS hosts."""
    original = {k.lower(): v for k, v in target.headers.items()}
    headers = {k.lower(): v for k, v in conditional_headers.items() if k.lower() in _CONDITIONAL}
    headers["accept-encoding"] = "identity"
    if original.get("user-agent"):
        headers["user-agent"] = original["user-agent"]
    if range_header:
        headers["range"] = range_header
    secrets = {k: original[k] for k in ("cookie", "authorization") if original.get(k)}
    if secrets and (url.port not in (None, 443) or not any(url.host == d or url.host.endswith("." + d) for d in _PROVIDER_DOMAINS.get(target.provider_id, ()))):
        raise _unavailable()
    if target.requires_cookie and not secrets.get("cookie"):
        raise _unavailable()
    headers.update(secrets)
    return headers, secrets


class PlaybackHttp:
    def __init__(self, *, client: httpx.AsyncClient | None = None, timeout: float = 30):
        self._client = client
        self._owns_client = client is None
        self.timeout = timeout

    async def validate_redirect(self, raw: str) -> str:
        url = _https_url(raw)
        try:
            async with asyncio.timeout(self.timeout):
                await vetted_address(url.host, url.port or 443)
        except (TimeoutError, ValueError, httpx.HTTPError):
            raise _unavailable() from None
        return str(url)

    @asynccontextmanager
    async def open(
        self, method: str, target: PlaybackTarget, range_header: str | None, conditional_headers: Mapping[str, str]
    ) -> AsyncIterator[httpx.Response]:
        if method not in {"GET", "HEAD"}:
            raise ValueError("unsupported playback method")
        validate_range(range_header)
        url = _https_url(target.url)
        if self._client is None:
            self._client = guarded_async_client(timeout=self.timeout, follow_redirects=False)
        headers, secrets = _request_headers(target, url, range_header, conditional_headers)
        response = None
        try:
            for _ in range(6):
                # A raw Request bypasses client cookies and inherited Authorization.
                request = httpx.Request(method, url, headers=headers)
                response = await self._client.send(request, stream=True, auth=None, follow_redirects=False)
                if response.status_code not in _REDIRECT:
                    if response.status_code not in {200, 206, 304, 412, 416}:
                        raise _unavailable()
                    yield response
                    return
                location = response.headers.get("location")
                if not location:
                    raise _unavailable()
                next_url = _https_url(str(url.join(location)))
                if _origin(next_url) != _origin(url):
                    for key in secrets:
                        headers.pop(key, None)
                await response.aclose()
                response = None
                url = next_url
            raise _unavailable()
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, TimeoutError):
            raise _unavailable() from None
        finally:
            if response is not None:
                await response.aclose()

    async def close(self):
        if self._owns_client and self._client:
            await self._client.aclose()
            self._client = None
