"""Scoring and candidate ranking for share TMDB resolver.

This module is meant to be pure (no network/DB/telegram).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from core.logging import get_biz_logger_adapter

from .constants import (
    COLLISION_RISK_MIN_COVERAGE,
    COLLISION_RISK_MIN_SCORE,
    COLLISION_WORDS_CJK,
    COLLISION_WORDS_EN,
    SHORT_TITLE_MIN_COVERAGE,
    SHORT_TITLE_MIN_SCORE,
)
from .hints.hints_validation import _is_garbage_hint
from .ports_access import tmdb
from .pre_resolve_support import CandidateShim

logger = get_biz_logger_adapter(__name__)


def _title_quality_score(title: str) -> float:
    """Heuristic quality score for candidate evidence titles."""
    t = (title or "").strip()
    if not t:
        return -1e9
    if _is_garbage_hint(t):
        return -1e6
    score = 0.0

    # Strongly prefer CJK titles when present.
    # Why: CN shares frequently have a short, high-signal CJK title (e.g. “轻年”),
    # while inner filenames contain longer English aliases (“Forever Young ...”).
    # In the refactor, length-based scoring could let the long English string win.
    if re.search(r"[\u4e00-\u9fff]", t):
        score += 26.0
        # Extra boost for very short CJK titles (2~4 chars) which are common and correct.
        if len(t) <= 4:
            score += 6.0

    if re.search(r"[A-Za-z]", t):
        score += 3.0

    # Keep length as a weak signal only (avoid long release strings dominating).
    score += min(len(t), 24) / 8.0
    if re.fullmatch(r"\d+", t):
        score -= 10.0
    if re.search(
        r"\b(1080p|2160p|x264|x265|h\.?264|h\.?265|webrip|web[- ]?dl|bluray|bdrip|hdr|dv)\b",
        t,
        re.IGNORECASE,
    ):
        score -= 3.0
    return score


def compute_collision_risk(title: str) -> dict:
    """Compute collision risk for a title (Requirement 9.1, 9.2, 9.3).

    Short or common-word titles have higher collision risk with other media.
    This function analyzes the title and returns risk information.

    Args:
        title: The title to analyze

    Returns:
        Dict with keys:
        - collision_risky: True if title has high collision risk
        - matched_words: List of collision-prone words found
        - token_count: Number of meaningful tokens in title
        - is_short_title: True if title is considered short
        - min_score_threshold: Minimum score required for auto-pick
        - min_coverage_threshold: Minimum coverage required for auto-pick
    """
    t = (title or "").strip()
    if not t:
        return {
            "collision_risky": True,
            "matched_words": [],
            "token_count": 0,
            "is_short_title": True,
            "min_score_threshold": COLLISION_RISK_MIN_SCORE,
            "min_coverage_threshold": COLLISION_RISK_MIN_COVERAGE,
        }

    # Extract tokens (words)
    tokens_en = [w.lower() for w in re.findall(r"[A-Za-z]{2,}", t)]
    tokens_cjk = re.findall(r"[\u4e00-\u9fff]+", t)

    # Check for collision-prone words
    matched_en = [w for w in tokens_en if w in COLLISION_WORDS_EN]
    matched_cjk = [w for w in tokens_cjk if w in COLLISION_WORDS_CJK]
    matched_words = matched_en + matched_cjk

    # Count meaningful tokens
    token_count = len(tokens_en) + len(tokens_cjk)

    # Determine if title is short
    is_short = token_count <= 2 or len(t) <= 6

    # Collision risk: short title with common words
    collision_risky = (is_short and len(matched_words) > 0) or (token_count <= 1) or (len(t) <= 3)

    # Determine thresholds based on risk
    if collision_risky:
        min_score = COLLISION_RISK_MIN_SCORE
        min_coverage = COLLISION_RISK_MIN_COVERAGE
    elif is_short:
        min_score = SHORT_TITLE_MIN_SCORE
        min_coverage = SHORT_TITLE_MIN_COVERAGE
    else:
        min_score = 0.85  # Default threshold
        min_coverage = 0.70

    return {
        "collision_risky": collision_risky,
        "matched_words": matched_words,
        "token_count": token_count,
        "is_short_title": is_short,
        "min_score_threshold": min_score,
        "min_coverage_threshold": min_coverage,
    }


def sort_candidates(cands: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Sort candidate dicts in place-safe way (higher score first)."""
    xs = [c for c in cands if isinstance(c, dict)]

    def key(c: Dict[str, Any]) -> Tuple[float, float, float]:
        try:
            sc = float(c.get("score") or 0.0)
        except (ValueError, TypeError) as e:
            logger.detail(f"分数解析失败（使用 0.0） - value={c.get('score') if isinstance(c, dict) else None}, 原因={type(e).__name__}")
            sc = 0.0
        try:
            vc = float(c.get("vote_count") or 0.0)
        except (ValueError, TypeError) as e:
            logger.detail(f"投票数解析失败（使用 0.0） - value={c.get('vote_count') if isinstance(c, dict) else None}, 原因={type(e).__name__}")
            vc = 0.0
        try:
            rt = float(c.get("rating") or 0.0)
        except (ValueError, TypeError) as e:
            logger.detail(f"评分解析失败（使用 0.0） - value={c.get('rating') if isinstance(c, dict) else None}, 原因={type(e).__name__}")
            rt = 0.0
        return (sc, rt, vc)

    xs.sort(key=key, reverse=True)
    return xs


def pick_best_candidate(cands: Iterable[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Return the top candidate after sorting."""
    xs = sort_candidates(cands)
    return xs[0] if xs else None


def _candidate_tmdb_id(candidate: Dict[str, Any]) -> Optional[int]:
    try:
        tid = int(candidate.get("tmdb_id") or 0)
    except (ValueError, TypeError) as e:
        logger.detail(f"TMDB ID 解析失败（跳过候选） - value={candidate.get('tmdb_id') if isinstance(candidate, dict) else None}, 原因={type(e).__name__}")
        return None
    return tid if tid > 0 else None


def _candidate_year(candidate: Dict[str, Any]) -> Optional[int]:
    try:
        return int(candidate.get("year")) if candidate.get("year") not in (None, "") else None
    except (ValueError, TypeError) as e:
        logger.detail(f"年份解析失败（视为无年份） - value={candidate.get('year') if isinstance(candidate, dict) else None}, 原因={type(e).__name__}")
        return None


def _candidate_numeric(candidate: Dict[str, Any], key: str, default: float = 0.0) -> float:
    try:
        return float(candidate.get(key) or default)
    except (ValueError, TypeError) as e:
        logger.detail(f"评分解析失败（使用 {default}） - value={candidate.get(key) if isinstance(candidate, dict) else None}, 原因={type(e).__name__}")
        return default


def _candidate_vote_count(candidate: Dict[str, Any]) -> int:
    try:
        return int(candidate.get("vote_count") or 0)
    except (ValueError, TypeError) as e:
        logger.detail(f"投票数解析失败（使用 0） - value={candidate.get('vote_count') if isinstance(candidate, dict) else None}, 原因={type(e).__name__}")
        return 0


def _candidate_extra_with_match(candidate: Dict[str, Any]) -> Dict[str, Any]:
    extra = dict(candidate)
    if "coverage" not in candidate:
        return extra
    extra.setdefault("_match", {})
    try:
        extra["_match"]["coverage"] = float(candidate.get("coverage") or 0.0)
    except (ValueError, TypeError) as e:
        coverage_value = candidate.get("coverage") if isinstance(candidate, dict) else None
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：覆盖率解析失败（已忽略） - value={coverage_value}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
    return extra


def _candidate_score_value(candidate: Dict[str, Any]) -> float:
    try:
        return float(candidate.get("_fused_score") if candidate.get("_fused_score") is not None else (candidate.get("score") or 0.0))
    except (ValueError, TypeError) as e:
        logger.detail(f"分数解析失败（使用 0.0） - value={candidate.get('_fused_score') if isinstance(candidate, dict) else None}, 原因={type(e).__name__}")
        return 0.0


def _scored_candidate_from_dict(candidate: Dict[str, Any]) -> Optional[tuple[CandidateShim, float]]:
    tid = _candidate_tmdb_id(candidate)
    if tid is None:
        return None
    cand = CandidateShim(
        tmdb_id=tid,
        media_type=str(candidate.get("media_type") or "movie").strip().lower() or "movie",
        title=str(candidate.get("title") or candidate.get("name") or "").strip(),
        year=_candidate_year(candidate),
        rating=_candidate_numeric(candidate, "rating", 0.0),
        vote_count=_candidate_vote_count(candidate),
        score=1.0,
        extra=_candidate_extra_with_match(candidate),
    )
    return cand, _candidate_score_value(candidate)


def _scored_candidates(candidates: Iterable[Dict[str, Any]]) -> list[tuple[CandidateShim, float]]:
    scored: list[tuple[CandidateShim, float]] = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        scored_candidate = _scored_candidate_from_dict(candidate)
        if scored_candidate is not None:
            scored.append(scored_candidate)
    return scored


def should_auto_pick_from_candidates(cands: Iterable[Dict[str, Any]]) -> bool:
    """Auto-pick decision using injected tmdb matcher port."""
    try:
        xs = sort_candidates(cands)
        return bool(tmdb().should_auto_pick(_scored_candidates(xs)))
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        logger.detail(f"自动选择判断失败（返回 False） - 原因={type(e).__name__}")
        return False
