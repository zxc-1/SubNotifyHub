from __future__ import annotations

import json
import re
from typing import List, Optional
from urllib.parse import urlsplit

import httpx

from core.http import async_request_with_retry, get_http_client
from settings.runtime import get_settings

from .request_control import DoubanFetchError, get_request_control, parse_retry_after


def _douban_headers(*, accept: str = "", referer: str = "") -> dict[str, str]:
    settings = get_settings()
    ua = str(getattr(settings, "HOTLIST_UA", getattr(settings, "DOUBAN_UA", "")) or "").strip()
    language = str(getattr(settings, "HOTLIST_ACCEPT_LANGUAGE", getattr(settings, "DOUBAN_ACCEPT_LANGUAGE", "")) or "").strip()
    headers = {
        "User-Agent": ua or "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Mobile Safari/537.36",
        "Accept-Language": language or "zh-CN,zh;q=0.9,en;q=0.6",
    }
    if accept:
        headers["Accept"] = accept
    if referer:
        headers["Referer"] = referer
    return headers


def validate_page_response(body: str, *, final_url: str = "") -> None:
    location = urlsplit(final_url)
    title = re.search(r"(?is)<title[^>]*>(.*?)</title>", body)
    title_text = title.group(1) if title else ""
    if (
        location.hostname == "sec.douban.com"
        or re.search(r"/(?:captcha|sec)(?:/|$)", location.path, re.I)
        or re.search(r"安全验证|验证码|异常请求|访问验证|captcha", title_text, re.I)
        or re.search(r"(?is)<(?:form|iframe)[^>]+(?:captcha|sec\.douban\.com)", body)
    ):
        raise DoubanFetchError("challenge", 300)
    if (
        re.search(r"/(?:accounts/)?login(?:/|$)", location.path, re.I)
        or re.search(r"登录豆瓣|豆瓣登录|登录.*Douban", title_text, re.I)
        or re.search(r"(?is)<form[^>]+(?:accounts/login|/login)[^>]*>.*?type=[\"']password", body)
    ):
        raise DoubanFetchError("unauthorized")
    if not body.strip():
        raise DoubanFetchError("invalid_payload")


async def _read_response(url: str, *, params: dict | None, timeout: float | None, headers: dict[str, str]) -> tuple[int, str, str]:
    if not url:
        raise DoubanFetchError("invalid_payload")
    settings = get_settings()
    proxy = str(getattr(settings, "DOUBAN_PROXY_URL", "") or "").strip()
    to = float(timeout if timeout is not None else getattr(settings, "HOTLIST_HTTP_TIMEOUT_SEC", getattr(settings, "DOUBAN_HTTP_TIMEOUT_SEC", 15)) or 15)
    control = get_request_control()

    async def read(cl: httpx.AsyncClient) -> tuple[int, str, str]:
        location = urlsplit(url)
        # Exclude credentials, query parameters and response bodies from retry logs.
        response = await async_request_with_retry(
            cl,
            "GET",
            url,
            params=params,
            headers=headers,
            timeout=to,
            max_attempts=1,
            retry_statuses=set(),
            log_ctx=f"{location.hostname}{location.path}",
        )
        try:
            status = response.status_code
            if status == 429:
                raise DoubanFetchError("rate_limited", parse_retry_after(response.headers.get("Retry-After")))
            body = response.text
            if body.strip():
                validate_page_response(body, final_url=str(response.url))
            if status in (401, 403):
                raise DoubanFetchError("unauthorized")
            if status < 200 or status >= 300:
                raise DoubanFetchError("network_error")
            if not body.strip():
                raise DoubanFetchError("invalid_payload")
            return status, body, response.headers.get("content-type", "").lower()
        finally:
            await response.aclose()

    async with control.permit(url):
        try:
            if proxy:
                async with httpx.AsyncClient(proxy=proxy, follow_redirects=True) as cl:
                    return await read(cl)
            return await read(await get_http_client())
        except DoubanFetchError as exc:
            if exc.reason in {"challenge", "rate_limited"}:
                control.reject(url, exc.reason, exc.retry_after or 300)
            raise
        except (httpx.HTTPError, OSError, ValueError, TypeError, RuntimeError):
            raise DoubanFetchError("network_error") from None


async def fetch_text(url: str, *, timeout: Optional[float] = None, headers: Optional[dict[str, str]] = None) -> str:
    hdrs = _douban_headers(accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8")
    hdrs.update(headers or {})
    _, body, _ = await _read_response(str(url or "").strip(), params=None, timeout=timeout, headers=hdrs)
    return body


async def fetch_json(
    url: str,
    *,
    params: Optional[dict] = None,
    timeout: Optional[float] = None,
    headers: Optional[dict[str, str]] = None,
) -> tuple[int, object, str]:
    hdrs = _douban_headers(accept="application/json, text/plain, */*")
    hdrs.update(headers or {})
    status, body, content_type = await _read_response(str(url or "").strip(), params=params, timeout=timeout, headers=hdrs)
    if content_type and "json" not in content_type:
        raise DoubanFetchError("invalid_payload")
    try:
        data = json.loads(body)
    except (TypeError, ValueError):
        raise DoubanFetchError("invalid_payload") from None
    from .parser_hotlist_ops import _iter_api_raw_items

    _iter_api_raw_items(data)
    return status, data, ""


async def fetch_collection_items(*, list_key: str, start: int = 0, count: int = 20, list_url: str = "") -> tuple[int, object, str]:
    lk = str(list_key or "").strip()
    if not lk:
        raise DoubanFetchError("invalid_payload")
    api = f"https://m.douban.com/rexxar/api/v2/subject_collection/{lk}/items"
    referer = str(list_url or "").strip() or f"https://m.douban.com/subject_collection/{lk}/"
    return await fetch_json(
        api,
        params={"start": max(0, int(start or 0)), "count": max(1, int(count or 20))},
        headers={"Referer": referer, "X-Requested-With": "XMLHttpRequest"},
    )


def _parse_aka_from_subject_html(html: str) -> List[str]:
    from .parser import parse_subject_aka

    return parse_subject_aka(html)


async def fetch_subject_aka(subject_id: str, *, timeout: Optional[float] = None) -> List[str]:
    from .resolver_context_ops import resolve_subject_aka

    return await resolve_subject_aka(subject_id)
