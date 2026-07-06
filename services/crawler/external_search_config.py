from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

DEFAULT_SEARCH_PROVIDERS: tuple[dict[str, str], ...] = (
    {"name": "JavDB", "url": "https://javdb.com/search?q=%s&f=all"},
    {"name": "JavBus", "url": "https://www.javbus.com/search/%s"},
    {"name": "JavLib", "url": "https://www.javlibrary.com/cn/vl_searchbyid.php?keyword=%s"},
    {"name": "missav", "url": "https://missav.com/search/%s"},
)

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
MAX_SEARCH_PROVIDERS = 12
MAX_SEARCH_PROVIDER_NAME_LENGTH = 24
MAX_SEARCH_PROVIDER_URL_LENGTH = 1024


def _has_control_chars(value: str) -> bool:
    return bool(_CONTROL_RE.search(value))


def _valid_provider(item: Any) -> dict[str, str] | None:
    if not isinstance(item, dict):
        return None
    raw_name = str(item.get("name") or "")
    raw_url = str(item.get("url") or "")
    if _has_control_chars(raw_name) or _has_control_chars(raw_url):
        return None
    name = raw_name.strip()
    url = raw_url.strip()
    if not name or len(name) > MAX_SEARCH_PROVIDER_NAME_LENGTH:
        return None
    if not url or len(url) > MAX_SEARCH_PROVIDER_URL_LENGTH:
        return None
    parsed = urlsplit(url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    if url.count("%s") != 1:
        return None
    return {"name": name, "url": url}


def normalize_search_providers(value: Any) -> tuple[list[dict[str, str]], bool]:
    if not isinstance(value, list):
        return [], True
    out: list[dict[str, str]] = []
    seen_names: set[str] = set()
    had_invalid = False
    for item in value[:MAX_SEARCH_PROVIDERS]:
        provider = _valid_provider(item)
        if provider is None:
            had_invalid = True
            continue
        key = provider["name"].lower()
        if key in seen_names:
            continue
        seen_names.add(key)
        out.append(provider)
    if len(value) > MAX_SEARCH_PROVIDERS:
        had_invalid = True
    return out, had_invalid


def search_providers_from_storage(config: dict[str, Any] | None) -> list[dict[str, str]]:
    data = dict(config or {})
    external_search = data.get("external_search")
    if not isinstance(external_search, dict) or "providers" not in external_search:
        return [dict(item) for item in DEFAULT_SEARCH_PROVIDERS]
    providers, _had_invalid = normalize_search_providers(external_search.get("providers"))
    return providers


def search_providers_to_storage(providers: list[dict[str, str]]) -> dict[str, Any]:
    return {"providers": [dict(item) for item in providers]}
