"""Strict HDHive and re0 URL identity.

HDHive 12-05 起改名 RE0、换到 re0.me。hdhive.com 已是在售的停放页：旧链接照样认，但一律换成现在的域名再请求，
登录 Cookie 和账号密码不能再发到那边。HDHive 功能代码里的地址都从这里取（tg_bot/common/url_patterns.py 转导出）。
"""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

HDHIVE_BASE_URL = "https://re0.me"
# 能收应用密钥和 OAuth 令牌的 OpenAPI 地址只有现在的域名；旧域名只在认链接时出现（_LEGACY_LINK_HOSTS）。
API_HOSTS = frozenset({"re0.me"})
_CURRENT_LINK_HOSTS = frozenset({"re0.me", "www.re0.me"})
_LEGACY_LINK_HOSTS = frozenset({"hdhive.com", "www.hdhive.com"})
_LINK_HOSTS = _CURRENT_LINK_HOSTS | _LEGACY_LINK_HOSTS
_DETAIL = re.compile(r"/(movie|tv|resource)/([A-Za-z0-9_-]{1,160})\Z")
_TOKEN = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class HDHiveURL:
    url: str
    kind: str
    slug: str


def canonical_hdhive_url(url: str) -> str | None:
    """把 HDHive 的地址（含旧域名 hdhive.com）换成现在的域名；不是 HDHive 的地址返回 None。

    路径、查询串原样保留，账号、端口、http 一律去掉，只按 ``HDHIVE_BASE_URL`` 请求。
    """
    try:
        parts = urlsplit(str(url or "").strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or host not in _LINK_HOSTS:
        return None
    base = urlsplit(HDHIVE_BASE_URL)
    return urlunsplit((base.scheme, base.netloc, parts.path, parts.query, parts.fragment))


def parse_hdhive_url(raw: str) -> HDHiveURL | None:
    """A whole HDHive detail-page URL on the current or legacy domain; ``url`` is always on the current domain."""
    try:
        target = urlsplit(raw.strip())
        if target.scheme not in {"https", "http"} or target.netloc.lower() not in _LINK_HOSTS or target.query or target.fragment:
            return None
        if match := _DETAIL.fullmatch(target.path):
            return HDHiveURL(f"{HDHIVE_BASE_URL}{target.path}", match[1], match[2])
    except ValueError:
        return None
    return None


def extract_hdhive_url(text: str) -> str | None:
    for match in _TOKEN.finditer(str(text or "")):
        token = match.group().rstrip(")]}.,;!?，。；）】")
        if detail := parse_hdhive_url(token.partition("?")[0].partition("#")[0]):
            return detail.url
    return None


def is_hdhive_url(url: str) -> bool:
    return parse_hdhive_url(str(url or "")) is not None
