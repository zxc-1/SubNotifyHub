"""Common URL pattern helpers.

Keep cross-feature URL match rules centralized here to avoid drift.

Current scope:
- HDHive URLs (used by parser / telegra resolver / feature handler)
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit

# HDHive 12-05 起改名 RE0、换到 re0.me。hdhive.com 已是在售的停放页：旧链接照样认，但一律换成现在的域名再请求，
# 登录 Cookie 和账号密码不能再发到那边。HDHive 功能代码里的地址都从这里取。
HDHIVE_BASE_URL = "https://re0.me"
_HDHIVE_CURRENT_HOSTS = frozenset({"re0.me", "www.re0.me"})
_HDHIVE_LEGACY_HOSTS = frozenset({"hdhive.com", "www.hdhive.com"})

# NOTE: keep it intentionally strict to avoid false positives.
_HDHIVE_RE = re.compile(r"https?://(?:www\.)?(?:re0\.me|hdhive\.com)/(?P<path>(?:tv|movie)/[\w-]+)", re.IGNORECASE)


def canonical_hdhive_url(url: str) -> str | None:
    """把 HDHive 的地址（含旧域名 hdhive.com）换成现在的域名；不是 HDHive 的地址返回 None。

    路径、查询串原样保留，账号、端口、http 一律去掉，只按 ``HDHIVE_BASE_URL`` 请求。
    """
    try:
        parts = urlsplit(str(url or "").strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or host not in _HDHIVE_CURRENT_HOSTS | _HDHIVE_LEGACY_HOSTS:
        return None
    base = urlsplit(HDHIVE_BASE_URL)
    return urlunsplit((base.scheme, base.netloc, parts.path, parts.query, parts.fragment))


def extract_hdhive_url(text: str) -> str | None:
    """Extract canonical HDHive URL from a text fragment.

    Some upstream sources (HTML attributes / markdown) may include trailing
    characters after URL (e.g. quotes, tags). This function returns the matched
    detail page on the current HDHive domain (legacy hdhive.com links are rewritten).
    """
    s = str(text or "").strip()
    if not s:
        return None
    m = _HDHIVE_RE.search(s)
    if not m:
        return None
    return f"{HDHIVE_BASE_URL}/{m.group('path')}"


def is_hdhive_url(url: str) -> bool:
    """Return True if the given URL looks like a HDHive detail page (current or legacy domain)."""
    u = str(url or "").strip()
    if not u:
        return False
    return _HDHIVE_RE.fullmatch(u) is not None
