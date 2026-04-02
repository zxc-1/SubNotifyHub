# -*- coding: utf-8 -*-
"""Episode set extraction functions.

This module provides functions for extracting episode information:
- _extract_episode_set: Extract episode numbers from evidence texts
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from core.logging import get_biz_logger_adapter

logger = get_biz_logger_adapter(__name__)

_RE_SE = re.compile(r"(?i)\bS(?P<s>\d{1,2})\s*E(?P<e>\d{1,3})\b")
_RE_E = re.compile(r"(?i)(?:\bEP?\s*)(?P<e>\d{1,3})\b")
_RE_CN = re.compile(r"第\s*(?P<e>\d{1,3})\s*集")


def _append_episode_value(target: List[int], value: str, *, warn_message: str) -> None:
    try:
        target.append(int(value))
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(f"{warn_message} - e={value}, 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。")


def _collect_standard_markers(texts: List[str]) -> Tuple[List[int], List[int]]:
    seasons: List[int] = []
    episodes: List[int] = []
    for tt in (str(t or "") for t in texts):
        if not tt:
            continue
        for match in _RE_SE.finditer(tt):
            try:
                seasons.append(int(match.group("s")))
            except (ValueError, TypeError, AttributeError) as e:
                logger.warn_once(
                    f"⚠️ 非关键异常已忽略：剧集解析失败（已忽略） - s={match.group('s')}, e={match.group('e')}, 原因={type(e).__name__}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                )
                continue
            _append_episode_value(
                episodes,
                match.group("e"),
                warn_message="⚠️ 非关键异常已忽略：剧集解析失败（已忽略）",
            )
        for match in _RE_CN.finditer(tt):
            _append_episode_value(
                episodes,
                match.group("e"),
                warn_message="⚠️ 非关键异常已忽略：中文剧集解析失败（已忽略）",
            )
    return seasons, episodes


def _collect_bare_episode_markers(texts: List[str], episodes: List[int]) -> None:
    for tt in (str(t or "") for t in texts):
        if not tt:
            continue
        for match in _RE_E.finditer(tt):
            _append_episode_value(
                episodes,
                match.group("e"),
                warn_message="⚠️ 非关键异常已忽略：裸剧集号解析失败（已忽略）",
            )


def _normalize_season_candidates(seasons: List[int]) -> Optional[int]:
    if not seasons:
        return None
    try:
        from collections import Counter

        return int(sorted(Counter(seasons).items(), key=lambda kv: (-kv[1], kv[0]))[0][0])
    except (ValueError, TypeError, AttributeError, KeyError, IndexError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：季度选择失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None


def _normalize_episodes(episodes: List[int]) -> List[int]:
    eps2: List[int] = []
    try:
        seen: set[int] = set()
        for episode in episodes:
            if not isinstance(episode, int):
                continue
            if episode <= 0 or episode > 2000 or episode in seen:
                continue
            seen.add(episode)
            eps2.append(episode)
        eps2.sort()
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：剧集列表规范化失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return []
    return eps2


def _extract_episode_set(texts: List[str]) -> Tuple[Optional[int], List[int]]:
    """Extract episode set from evidence texts.

    Scans evidence texts for episode markers (S01E03, EP12, 第3集, etc.)
    and returns the detected season and sorted unique episode numbers.

    Returns:
        Tuple of (season_from_marker, sorted_unique_episodes)
        - season_from_marker: The most frequent season number found, or None
        - sorted_unique_episodes: List of unique episode numbers, sorted
    """
    if not texts:
        return None, []

    s_cands, eps = _collect_standard_markers(texts)
    if s_cands:
        _collect_bare_episode_markers(texts, eps)
    return _normalize_season_candidates(s_cands), _normalize_episodes(eps)
