"""扫码登录共用的网页请求工具：只在网盘自己的域名内跟随跳转，按 Cookie jar 规则取 Cookie。"""

from __future__ import annotations

from collections.abc import Mapping
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from services.netdisk_rapid.errors import NetdiskRapidError

_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 8


def https_within(url: str, domain: str) -> str | None:
    """``url`` 属于 ``domain`` 或其子域时返回升级为 https 的地址，否则返回 None。"""

    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme not in {"http", "https"} or not (host == domain or host.endswith(f".{domain}")):
        return None
    return urlunsplit(("https", parts.netloc, parts.path, parts.query, parts.fragment))


async def get_checked(
    client: httpx.AsyncClient,
    url: str,
    *,
    provider: str,
    params: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
) -> httpx.Response:
    # httpx 0.28 下传空 params 会清掉 URL 自带的查询串（二维码图的 sign、跳转里的 ticket），没有参数时必须传 None。
    query = dict(params) if params else None
    try:
        response = await client.get(url, params=query, headers=dict(headers or {}), follow_redirects=False)
    except httpx.HTTPError as exc:
        raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", f"{provider} login request failed") from exc
    return checked(response, provider=provider)


def checked(response: httpx.Response, *, provider: str) -> httpx.Response:
    if response.status_code >= 500:
        raise NetdiskRapidError("NATIVE_PROVIDER_UPSTREAM_FAILED", f"{provider} login request failed")
    if response.status_code >= 400:
        raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", f"{provider} login request was rejected")
    return response


async def follow_within(
    client: httpx.AsyncClient,
    url: str,
    *,
    domain: str,
    provider: str,
    params: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
) -> str:
    """手动跟随 3xx，只在 ``domain`` 内走（登录 Cookie 不会被带出去）；返回最后停下的地址。"""

    response = await get_checked(client, url, provider=provider, params=params, headers=headers)
    current = str(response.url)
    for _ in range(_MAX_REDIRECTS):
        location = response.headers.get("location")
        target = https_within(urljoin(current, location), domain) if location else None
        if response.status_code not in _REDIRECTS or target is None:
            return current
        response = await get_checked(client, target, provider=provider, headers=headers)
        current = str(response.url)
    return current


def jar_cookie_header(client: httpx.AsyncClient, url: str) -> str:
    """用 Cookie jar 自己的域名/路径匹配规则，算出访问 ``url`` 时真正会发送的 Cookie。"""

    probe = httpx.Request("GET", url)
    client.cookies.set_cookie_header(probe)
    return probe.headers.get("cookie", "")


def cookie_pairs(header: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for part in header.split(";"):
        name, sep, value = part.strip().partition("=")
        if sep and name:
            pairs.setdefault(name, value)
    return pairs


__all__ = ["checked", "cookie_pairs", "follow_within", "get_checked", "https_within", "jar_cookie_header"]
