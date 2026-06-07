from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

from .similarity import match_meta
from .types import Candidate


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
        names.extend(alias.strip() for alias in aliases if isinstance(alias, str) and alias.strip())
    return list(dict.fromkeys(names))


def _best_title_match(
    query_title: str,
    names: List[str],
    *,
    idf: Optional[Dict[str, float]],
    cn_tag_cleanup_mode: str,
) -> tuple[float, float, str]:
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


def _year_adjustment(query_year: Optional[int], cand_year: Optional[int]) -> float:
    if not query_year or not cand_year:
        return 0.0
    dy = abs(int(query_year) - int(cand_year))
    if dy == 0:
        return 0.10
    if dy == 1:
        return 0.05
    if dy == 2:
        return -0.02
    if dy <= 5:
        return -0.12
    if dy <= 10:
        return -0.20
    return -0.35


def _safe_int(value: object, default: int = 0) -> int:
    try:
        return int(value) if value is not None else default
    except (ValueError, TypeError):
        return default


def _safe_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value) if value is not None else default
    except (ValueError, TypeError):
        return default


def _year_prior(query_year: Optional[int], cand_year: Optional[int]) -> float:
    if not query_year or not cand_year:
        return 0.5
    try:
        dy = abs(int(cand_year) - int(query_year))
        return max(0.0, 1.0 - 0.35 * float(dy))
    except (ValueError, TypeError):
        return 0.5


def _direct_title_prior(best_name: str, cand: Candidate) -> float:
    try:
        if best_name and cand.title and str(best_name).strip().lower() == str(cand.title).strip().lower():
            return 1.0
    except (ValueError, TypeError, AttributeError):
        return 0.0
    return 0.0


def _near_perfect_score(score: float, query_year: Optional[int], cand: Candidate, best_name: str) -> float:
    if score < 0.995:
        return score
    extra = cand.extra or {}
    vote_count = cand.vote_count if cand.vote_count is not None else extra.get("vote_count")
    vc_q = min(1.0, math.log1p(max(_safe_int(vote_count), 0)) / math.log1p(5000.0))
    pop_q = min(1.0, math.log1p(max(_safe_float(extra.get("popularity")), 0.0)) / math.log1p(100.0))
    year_q = _year_prior(query_year, cand.year)
    direct_match = _direct_title_prior(best_name, cand)
    q2 = max(0.0, min(1.0, float(0.45 * year_q + 0.30 * vc_q + 0.15 * pop_q + 0.10 * direct_match)))
    return 0.985 + 0.015 * q2


def _attach_match_meta(cand: Candidate, *, coverage: float, matched_name: str) -> None:
    try:
        if cand.extra is None:
            cand.extra = {}
        match = cand.extra.get("_match")
        if not isinstance(match, dict):
            match = {}
        match["coverage"] = float(coverage)
        match["matched_name"] = matched_name
        cand.extra["_match"] = match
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
    best_score, best_coverage, best_name = _best_title_match(
        query_title,
        _candidate_names(cand),
        idf=idf,
        cn_tag_cleanup_mode=cn_tag_cleanup_mode,
    )
    score = max(0.0, min(1.0, float(best_score + _year_adjustment(query_year, cand.year))))
    score = _near_perfect_score(score, query_year, cand, best_name)
    coverage = max(0.0, min(1.0, float(best_coverage)))
    _attach_match_meta(cand, coverage=coverage, matched_name=best_name)
    return score, coverage, best_name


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
