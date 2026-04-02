from __future__ import annotations

from typing import Any, Iterable, Optional

from . import parser_hotlist_ops, parser_subject_ops
from .models import HotlistItem, HotlistResult


def extract_imdb_id_from_html(html: str) -> str:
    return parser_subject_ops.extract_imdb_id_from_html(html)


def normalize_title_for_tmdb_search(title: str) -> str:
    return parser_subject_ops.normalize_title_for_tmdb_search(title)


def title_consistent(expected_title: str, resolved_name: str) -> bool:
    return parser_subject_ops.title_consistent(expected_title, resolved_name)


def extract_season_and_clean_title(title: str) -> tuple[str, Optional[int]]:
    return parser_subject_ops.extract_season_and_clean_title(title)


def infer_season_candidate_from_suffix(title: str) -> tuple[str, Optional[int], Optional[str]]:
    return parser_subject_ops.infer_season_candidate_from_suffix(title)


def parse_subject_meta(html: str) -> dict[str, Any]:
    return parser_subject_ops.parse_subject_meta(html)


def parse_subject_aka(html: str) -> list[str]:
    return parser_subject_ops.parse_subject_aka(html)


def _extract_hotlist_title_from_html(html: str) -> str:
    return parser_hotlist_ops._extract_hotlist_title_from_html(html)


def _parse_hotlist_items_from_next_data(html: str) -> tuple[list[HotlistItem], str]:
    return parser_hotlist_ops._parse_hotlist_items_from_next_data(html)


def _parse_hotlist_items_from_html(html: str) -> list[HotlistItem]:
    return parser_hotlist_ops._parse_hotlist_items_from_html(html)


def _extract_api_title(data: Any, list_key: str) -> str:
    return parser_hotlist_ops._extract_api_title(data, list_key)


def _iter_api_raw_items(data: Any) -> list[dict[str, Any]]:
    return parser_hotlist_ops._iter_api_raw_items(data)


def _map_api_hotlist_item(*, start: int, idx: int, payload: dict[str, Any]) -> Optional[HotlistItem]:
    return parser_hotlist_ops._map_api_hotlist_item(start=start, idx=idx, payload=payload)


def parse_hotlist_page(list_url: str, html: str) -> HotlistResult:
    return parser_hotlist_ops.parse_hotlist_page(list_url, html)


def parse_hotlist_api_items(*, list_key: str, list_url: str, data: Any, start: int = 0) -> HotlistResult:
    return parser_hotlist_ops.parse_hotlist_api_items(list_key=list_key, list_url=list_url, data=data, start=start)


def compute_items_hash(items: Iterable[HotlistItem]) -> str:
    return parser_hotlist_ops.compute_items_hash(items)


__all__ = [
    "compute_items_hash",
    "extract_imdb_id_from_html",
    "extract_season_and_clean_title",
    "infer_season_candidate_from_suffix",
    "normalize_title_for_tmdb_search",
    "parse_hotlist_api_items",
    "parse_hotlist_page",
    "parse_subject_aka",
    "parse_subject_meta",
    "title_consistent",
]
