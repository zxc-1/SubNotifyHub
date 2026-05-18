from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from core.http.retry import async_request_with_retry, async_request_with_retry_json
from core.logging import get_biz_logger
from crawler.fetchers.http_client import get_crawler_http_client

biz = get_biz_logger(__name__)


def _merge_cookie_header(headers: Mapping[str, str] | None, cookies: Mapping[str, str] | None) -> dict[str, str]:
    h = dict(headers or {})
    if cookies:
        # Merge into Cookie header (httpx cookies jar is not wired through core/http/retry)
        ck = "; ".join([f"{k}={v}" for k, v in dict(cookies).items() if str(k).strip()])
        if ck:
            if h.get("Cookie"):
                h["Cookie"] = h["Cookie"].rstrip(";") + "; " + ck
            else:
                h["Cookie"] = ck
    return h


class HttpFetcher:
    """HTTP fetcher with retry strategy.

    Supports runtime network settings (UA/proxy/timeout) from UI overrides.
    """

    def __init__(
        self,
        *,
        user_agent: str | None = None,
        proxy_url: str | None = None,
        timeout_s: float = 25.0,
    ):
        self.user_agent = str(user_agent or "").strip() or None
        self.proxy_url = str(proxy_url or "").strip() or None
        self.timeout_s = float(timeout_s or 0) if timeout_s else 25.0
        if self.timeout_s <= 0:
            self.timeout_s = 25.0

    async def get_text(
        self,
        url: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        cookies: Optional[Mapping[str, str]] = None,
        timeout: float | None = None,
    ) -> str:
        response = await self.get_text_response(url, headers=headers, cookies=cookies, timeout=timeout)
        return response.text

    async def get_text_response(
        self,
        url: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        cookies: Optional[Mapping[str, str]] = None,
        timeout: float | None = None,
    ) -> "HttpTextResponse":
        client = await get_crawler_http_client(
            user_agent=self.user_agent,
            proxy_url=self.proxy_url,
            timeout_s=float(timeout or self.timeout_s),
        )
        response = await async_request_with_retry(
            client,
            method="GET",
            url=url,
            headers=_merge_cookie_header(headers, cookies),
            timeout=float(timeout or self.timeout_s),
        )
        try:
            return HttpTextResponse(
                status=response.status_code,
                final_url=str(response.url),
                headers=_response_headers_dict(response),
                text=response.text or "",
                set_cookie_headers=_response_set_cookie_headers(response),
                cookies=_response_cookies_dict(response),
            )
        finally:
            await response.aclose()

    async def get_json(
        self,
        url: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        cookies: Optional[Mapping[str, str]] = None,
        timeout: float | None = None,
    ) -> Any:
        client = await get_crawler_http_client(
            user_agent=self.user_agent,
            proxy_url=self.proxy_url,
            timeout_s=float(timeout or self.timeout_s),
        )
        _status, js, _snip = await async_request_with_retry_json(
            client,
            method="GET",
            url=url,
            headers=_merge_cookie_header(headers, cookies),
            timeout=float(timeout or self.timeout_s),
        )
        return js

    async def get_bytes(
        self,
        url: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        cookies: Optional[Mapping[str, str]] = None,
        timeout: float | None = None,
    ) -> bytes:
        response = await self.get_bytes_response(url, headers=headers, cookies=cookies, timeout=timeout)
        return response.body

    async def get_bytes_response(
        self,
        url: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        cookies: Optional[Mapping[str, str]] = None,
        timeout: float | None = None,
    ) -> "HttpBytesResponse":
        client = await get_crawler_http_client(
            user_agent=self.user_agent,
            proxy_url=self.proxy_url,
            timeout_s=float(timeout or self.timeout_s),
        )
        response = await async_request_with_retry(
            client,
            method="GET",
            url=url,
            headers=_merge_cookie_header(headers, cookies),
            timeout=float(timeout or self.timeout_s),
        )
        try:
            return HttpBytesResponse(
                status=response.status_code,
                final_url=str(response.url),
                headers=_response_headers_dict(response),
                body=response.content,
                set_cookie_headers=_response_set_cookie_headers(response),
                cookies=_response_cookies_dict(response),
            )
        finally:
            await response.aclose()


@dataclass(slots=True)
class HttpTextResponse:
    status: int | None
    final_url: str | None
    headers: dict[str, str] = field(default_factory=dict)
    text: str = ""
    set_cookie_headers: list[str] = field(default_factory=list)
    cookies: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class HttpBytesResponse:
    status: int | None
    final_url: str | None
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    set_cookie_headers: list[str] = field(default_factory=list)
    cookies: dict[str, str] = field(default_factory=dict)


def _response_headers_dict(response) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return {str(k): str(v) for k, v in response.headers.items()}


def _response_set_cookie_headers(response) -> list[str]:  # type: ignore[no-untyped-def]
    get_list = getattr(response.headers, "get_list", None)
    if callable(get_list):
        return [str(v) for v in get_list("set-cookie")]
    value = response.headers.get("set-cookie")
    return [str(value)] if value else []


def _response_cookies_dict(response) -> dict[str, str]:  # type: ignore[no-untyped-def]
    try:
        return {str(k): str(v) for k, v in response.cookies.items()}
    except Exception:
        return {}
