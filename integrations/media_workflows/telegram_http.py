"""HTTP transport for Telegram public pages with an explicit proxy policy."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import TYPE_CHECKING
from urllib.parse import urlunsplit

import httpx

from domain.media_workflows.errors import MediaWorkflowError

if TYPE_CHECKING:
    from services.media_workflows.config import TelegramProxy


async def telegram_http_get(
    url: str,
    *,
    proxy: TelegramProxy,
    timeout: float,
    proxy_auth: tuple[str, str] | None = None,
    max_bytes: int = 1_048_576,
    headers: Mapping[str, str] | None = None,
) -> httpx.Response:
    """Fetch one bounded response. Redirect policy belongs to the caller."""
    request = httpx.Request("GET", url, headers=headers)
    request.headers["Accept-Encoding"] = "identity"
    try:
        async with asyncio.timeout(timeout):
            if proxy.enabled and proxy.scheme == "socks5":
                return await _socks_get(request, proxy, proxy_auth, timeout, max_bytes)
            proxy_option = httpx.Proxy(_proxy_url(proxy, "http"), auth=proxy_auth) if proxy.enabled else None
            async with httpx.AsyncClient(proxy=proxy_option, trust_env=False) as client:
                response = await client.send(request, stream=True, follow_redirects=False)
                try:
                    body = bytearray()
                    async for chunk in response.aiter_raw(chunk_size=8192):
                        body.extend(chunk)
                        _check_body(response.headers, len(body), max_bytes)
                    _check_body(response.headers, len(body), max_bytes)
                    return httpx.Response(response.status_code, headers=response.headers, content=bytes(body), request=request)
                finally:
                    await response.aclose()
    except MediaWorkflowError:
        raise
    except Exception:
        reason = "TELEGRAM_PROXY_UNAVAILABLE" if proxy.enabled else "TELEGRAM_NETWORK_UNAVAILABLE"
        raise MediaWorkflowError(reason, "Telegram public page transport is unavailable", retryable=True) from None


def _check_body(headers: Mapping[str, str], length: int, max_bytes: int) -> None:
    if length > max_bytes:
        raise MediaWorkflowError("SEARCH_RESPONSE_TOO_LARGE", "Telegram public page exceeds response budget")
    if headers.get("Content-Encoding", "identity").lower() != "identity":
        raise MediaWorkflowError("SEARCH_CONTENT_ENCODING_UNSUPPORTED", "Telegram public page used unexpected content encoding")


def _proxy_url(proxy: TelegramProxy, scheme: str) -> str:
    host = proxy.host
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return urlunsplit((scheme, f"{host}:{proxy.port}", "", "", ""))


async def _socks_get(request: httpx.Request, proxy: TelegramProxy, auth, timeout: float, max_bytes: int) -> httpx.Response:
    # The pinned urllib3-future AsyncSOCKSProxyManager uses python-socks.
    # HTTPX's native SOCKS transport has a different dependency.
    from urllib3_future.contrib.socks import AsyncSOCKSProxyManager

    username, password = auth or (None, None)
    proxy_url = _proxy_url(proxy, "socks5h" if proxy.rdns else "socks5")
    async with AsyncSOCKSProxyManager(proxy_url, username=username, password=password) as manager:
        response = await manager.request(
            "GET",
            str(request.url),
            headers=dict(request.headers),
            timeout=timeout,
            redirect=False,
            retries=False,
            preload_content=False,
            decode_content=False,
        )
        try:
            body = await response.read(max_bytes + 1, decode_content=False)
            _check_body(response.headers, len(body), max_bytes)
            return httpx.Response(response.status, headers=list(response.headers.items()), content=body, request=request)
        finally:
            await response.close()
