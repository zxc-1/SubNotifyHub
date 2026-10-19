"""Forward-Bridge: season selection parsing.

This module is pure (no network / no global mutation) and can be unit-tested
independently.
"""

from __future__ import annotations

import re
from typing import Any, List

from core.logging import get_biz_logger

from .models import ForwardSubscribePayload

biz = get_biz_logger(__name__)


_ALL_SEASON_MARKERS = {"all", "*", "any"}


def _is_all_season_marker(value: str) -> bool:
    return value.strip().lower() in _ALL_SEASON_MARKERS


def _nonnegative_unique_seasons(nums: list[int]) -> list[int]:
    return sorted({n for n in nums if isinstance(n, int) and n >= 0})


def _parse_season_string(raw: str) -> tuple[bool, List[int]]:
    s = raw.strip().lower()
    if not s or _is_all_season_marker(s):
        return True, []
    try:
        nums = [int(x) for x in re.findall(r"\d+", s)]
        nums = _nonnegative_unique_seasons(nums)
        return (len(nums) == 0), nums
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ [季数字符串解析]失败：无法从字符串中提取有效的季数。"
            "可能原因：字符串格式不符合预期、正则表达式匹配失败、数字转换错误。"
            "影响：将该字符串视为无效输入，返回空季数列表",
            input=repr(s),
            reason=type(e).__name__,
        )
        return False, []


def _parse_season_item(raw: Any) -> list[int]:
    try:
        if isinstance(raw, int):
            return [int(raw)]
        if isinstance(raw, str):
            return [int(x) for x in re.findall(r"\d+", raw)]
        return [int(raw)]
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ [季数列表项解析]失败：无法将列表中的某个元素转换为有效季数，跳过该项。"
            "可能原因：元素不是数字、字符串格式错误、类型不支持转换。"
            "影响：该元素将被忽略，不会加入季数列表",
            item=repr(raw),
            reason=type(e).__name__,
        )
        return []


def _parse_season_list(raw: list | tuple) -> tuple[bool, List[int]]:
    if len(raw) == 0:
        return True, []
    lowered = [it.strip().lower() for it in raw if isinstance(it, str)]
    if any(x in _ALL_SEASON_MARKERS for x in lowered):
        return True, []

    seasons: list[int] = []
    for item in raw:
        seasons.extend(_parse_season_item(item))
    seasons = _nonnegative_unique_seasons(seasons)
    if not seasons:
        return True, []
    return False, seasons


def _parse_selected_seasons(raw: Any) -> tuple[bool, List[int]]:
    """Parse MediaHelp params.selected_seasons.

    Returns (is_all_seasons, seasons_int).

    We treat the following as "all seasons":
      - None / missing
      - [] / empty string
      - "all" / "ALL" / "*" (string)
      - ["all"] / ["*"] (list)

    Season 0 is the TMDB/MediaHelp specials season, not an all-seasons marker.
    Otherwise we try to extract integer season numbers from items.
    """
    if raw is None:
        return True, []

    if isinstance(raw, str):
        return _parse_season_string(raw)

    if isinstance(raw, (list, tuple)):
        return _parse_season_list(raw)

    return True, []


def parse_selected_seasons(raw: Any) -> tuple[bool, List[int]]:
    """Public wrapper for season parsing."""
    return _parse_selected_seasons(raw)


def guess_media_type(payload: ForwardSubscribePayload) -> str:
    """根据 Forward type 粗略判断 movie / tv。"""
    if payload.season is not None:
        return "tv"
    t = (payload.type or "").strip().lower()
    if any(k in t for k in ("剧", "tv", "series", "show")):
        return "tv"
    return "movie"


__all__ = ["_parse_selected_seasons", "parse_selected_seasons", "guess_media_type"]
