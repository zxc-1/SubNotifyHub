"""Canonical, credential-free user entry links for ordinary site searches."""

import re
from html import unescape
from urllib.parse import parse_qs, unquote, urlencode

from services.media_workflows.stores.events import clean_event_text

PUBLIC_SEARCH_PAGES = {
    "dian115": ("https://m.dian115.com/discover", "q", {}),
    "re0": ("https://re0.me/search", "query", {"type": "multi", "page": "1"}),
}
_BOT_ENTRY = re.compile(r"https://t\.me/[A-Za-z][A-Za-z0-9_]{4,31}")
_RESOURCE = re.compile(r"(?:[a-z][a-z0-9+.-]*://|magnet:\?|//|(?:[a-z0-9-]+\.)+[a-z]{2,}/)\S+", re.I)
_ACCESS_CODE = re.compile(r"(?:提取码|访问码|分享口令|口令|密码|access\s+code|pwd|password|passkey)\s*[:=：]\s*\S+", re.I)


_EMPTY_SEARCH = re.compile(
    r"(?:未找到|没有找到)(?:相关)?(?:资源|影视|(?:搜索)?结果)?|(?:没有|暂无|无)(?:相关)?(?:资源|影视|(?:搜索)?结果)|no (?:search )?results(?: found)?", re.I
)


def is_empty_search_notice(text: str) -> bool:
    return _EMPTY_SEARCH.fullmatch(text.strip(" \t\r\n。！!.")) is not None


def public_search_term(value: str) -> str:
    if len(value) > 4000:
        return ""
    for _ in range(8):
        decoded = unescape(unquote(value))
        if decoded == value:
            break
        value = decoded
    else:
        return ""
    term = " ".join(_ACCESS_CODE.sub(" ", _RESOURCE.sub(" ", value)).split())
    return term[:100] if clean_event_text(term) == term else ""


def public_search_url(source_id: str, term: str) -> str:
    if source_id not in PUBLIC_SEARCH_PAGES:
        raise ValueError("unsupported public search source")
    page, field, params = PUBLIC_SEARCH_PAGES[source_id]
    return f"{page}?{urlencode({field: public_search_term(term), **params})}"


def validated_site_entry(source_id: object, url: object) -> str | None:
    if not isinstance(source_id, str) or source_id not in PUBLIC_SEARCH_PAGES or not isinstance(url, str) or len(url) > 2048:
        return None
    if _BOT_ENTRY.fullmatch(url):
        return url
    page, field, _ = PUBLIC_SEARCH_PAGES[source_id]
    if not url.startswith(page + "?"):
        return None
    query = parse_qs(url[len(page) + 1 :], keep_blank_values=True)
    term = query.get(field, [""])[0]
    return url if public_search_url(source_id, term) == url else None
