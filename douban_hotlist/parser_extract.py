from __future__ import annotations

from typing import Any, Optional

from .models import HotlistItem


def extract_page_items(html: str) -> tuple[list[HotlistItem], str]:
    from . import parser as parser_module

    title = parser_module._extract_hotlist_title_from_html(html)
    items, json_title = parser_module._parse_hotlist_items_from_next_data(html or "")
    if not title and json_title:
        title = json_title
    if not items:
        items = parser_module._parse_hotlist_items_from_html(html or "")
    return items, title


def extract_api_title(data: Any, list_key: str) -> str:
    from . import parser as parser_module

    return parser_module._extract_api_title(data, list_key)


def iter_api_raw_items(data: Any) -> list[dict[str, Any]]:
    from . import parser as parser_module

    return parser_module._iter_api_raw_items(data)


def map_api_hotlist_item(*, start: int, idx: int, payload: dict[str, Any]) -> Optional[HotlistItem]:
    from . import parser as parser_module

    return parser_module._map_api_hotlist_item(start=start, idx=idx, payload=payload)


__all__ = ["extract_api_title", "extract_page_items", "iter_api_raw_items", "map_api_hotlist_item"]
