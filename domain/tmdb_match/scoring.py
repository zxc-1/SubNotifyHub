from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from .similarity import match_meta
from .types import Candidate


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value) if value is not None else default
    except (ValueError, TypeError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value) if value is not None else default
    except (ValueError, TypeError):
        return default


def _coerce_optional_year(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def _candidate_names(cand: Candidate) -> List[str]:
    names: List[str] = []
    if cand.title:
        names.append(str(cand.title))
    extra = cand.extra or {}
    for key in ("original_title", "original_name", "title", "name"):
        value = extra.get(key)
        if isinstance(value, str) and value.strip():
            names.append(value.strip())

    aliases = extra.get("_aliases") if isinstance(extra, dict) else None
    if isinstance(aliases, list):
        for alias in aliases:
            if isinstance(alias, str) and alias.strip():
                names.append(alias.strip())

    seen = set()
    unique_names: List[str] = []
    for name in names:
        if name not in seen:
            seen.add(name)
            unique_names.append(name)
    return unique_names


def _best_title_match(
    *,
    query_title: str,
    names: List[str],
    idf: Optional[Dict[str, float]],
    cn_tag_cleanup_mode: str,
) -> Tuple[float, float, str]:
    best_score = 0.0
    best_coverage = 0.0
    best_name = ""
    for name in names:
        score, coverage = match_meta(query_title, name, idf=idf, cn_tag_cleanup_mode=cn_tag_cleanup_mode)
        if score > best_score:
            best_score = float(score)
            best_coverage = float(coverage)
            best_name = str(name)
    return best_score, best_coverage, best_name


def _apply_year_proximity(score: float, query_year: Optional[int], cand_year: Optional[int]) -> float:
    if not query_year or not cand_year:
        return _clamp01(score)
    dy = abs(query_year - cand_year)
    if dy == 0:
        score += 0.10
    elif dy == 1:
        score += 0.05
    elif dy == 2:
        score -= 0.02
    elif dy <= 5:
        score -= 0.12
    elif dy <= 10:
        score -= 0.20
    else:
        score -= 0.35
    return _clamp01(score)


def _log_quality(value: Any, *, scale: float) -> float:
    return min(1.0, math.log1p(max(_safe_float(value), 0.0)) / math.log1p(scale))


def _year_quality(query_year: Optional[int], cand_year: Optional[int]) -> float:
    if not query_year or not cand_year:
        return 0.5
    return max(0.0, 1.0 - 0.35 * float(abs(cand_year - query_year)))


def _direct_title_match(best_name: str, cand: Candidate) -> float:
    try:
        if best_name and cand.title and str(best_name).strip().lower() == str(cand.title).strip().lower():
            return 1.0
    except (ValueError, TypeError, AttributeError):
        return 0.0
    return 0.0


def _soft_saturate_perfect_match(
    *,
    score: float,
    cand: Candidate,
    best_name: str,
    query_year: Optional[int],
    cand_year: Optional[int],
) -> float:
    if score < 0.995:
        return score
    try:
        extra = cand.extra or {}
        vote_count = cand.vote_count if cand.vote_count is not None else extra.get("vote_count")
        vote_quality = _log_quality(_safe_int(vote_count), scale=5000.0)
        popularity_quality = _log_quality(extra.get("popularity"), scale=100.0)
        combined_quality = (
            0.45 * _year_quality(query_year, cand_year) + 0.30 * vote_quality + 0.15 * popularity_quality + 0.10 * _direct_title_match(best_name, cand)
        )
        return 0.985 + 0.015 * _clamp01(combined_quality)
    except (ValueError, TypeError, AttributeError):
        return score


def _store_match_metadata(cand: Candidate, *, coverage: float, matched_name: str) -> None:
    try:
        if cand.extra is None:
            cand.extra = {}
        match_info = cand.extra.get("_match")
        if not isinstance(match_info, dict):
            match_info = {}
        match_info["coverage"] = float(coverage)
        match_info["matched_name"] = matched_name
        cand.extra["_match"] = match_info
    except (TypeError, ValueError, AttributeError):
        pass


def score_candidate_meta(
    query_title: str,
    query_year: Optional[int],
    cand: Candidate,
    *,
    idf: Optional[Dict[str, float]] = None,
    cn_tag_cleanup_mode: str = "conservative",
) -> Tuple[float, float, str]:
    """Return (score, coverage, matched_name)."""
    query_year_i = _coerce_optional_year(query_year)
    cand_year_i = _coerce_optional_year(cand.year)
    best_s, best_cov, best_name = _best_title_match(
        query_title=query_title,
        names=_candidate_names(cand),
        idf=idf,
        cn_tag_cleanup_mode=cn_tag_cleanup_mode,
    )
    score = _apply_year_proximity(float(best_s), query_year_i, cand_year_i)
    score = _soft_saturate_perfect_match(
        score=score,
        cand=cand,
        best_name=best_name,
        query_year=query_year_i,
        cand_year=cand_year_i,
    )
    _store_match_metadata(cand, coverage=best_cov, matched_name=best_name)

    return score, _clamp01(float(best_cov)), best_name


def score_candidate(
    query_title: str,
    query_year: Optional[int],
    cand: Candidate,
    *,
    cn_tag_cleanup_mode: str = "conservative",
) -> float:
    """Score a TMDB candidate against a query title/year."""
    return score_candidate_meta(
        query_title,
        query_year,
        cand,
        cn_tag_cleanup_mode=cn_tag_cleanup_mode,
    )[0]
