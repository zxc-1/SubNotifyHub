"""Auto-pick policy (1.5.x compatible).

This module intentionally mirrors the 1.5.x tg_bot/tmdb_match_core.py
`should_auto_pick` behavior so that refactors do not change user-facing
matching decisions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from .types import Candidate

_YEAR_IN_TITLE_RE = re.compile(r"\((19\d{2}|20\d{2})\)")
_COLLISION_TOKENS = {
    "man",
    "one",
    "family",
    "home",
    "love",
    "world",
    "life",
    "day",
    "night",
    "story",
    "journey",
    "the",
    "a",
    "an",
    "and",
    "男人",
    "一个",
    "家庭",
    "家",
    "爱情",
    "世界",
    "人生",
    "故事",
    "旅程",
}


@dataclass(frozen=True)
class QueryProfile:
    title: str
    token_count: int
    tokens: list[str]
    collision_risky: bool


@dataclass(frozen=True)
class ShareFlowSignals:
    best: float
    second_score: float
    best_cov: float
    second_cov: float
    selected_hints_count: int
    has_main_hint: bool
    force_media_type: str
    standard_rate: float
    episode_count: int
    episode_best_count: int
    count_mismatch: bool
    query_year: Optional[int]
    support_count: int
    support_weight: int
    support_main: int
    top1_support_count: int
    top1_support_weight: int
    top1_support_main: int
    require_consensus: bool
    effective_support: int
    effective_weight: int
    effective_main: int
    media_type: str
    candidate_year: Optional[int]
    title_year: Optional[int]
    episode_score: float


ShareFlowGate = Callable[[ShareFlowSignals, QueryProfile], bool]


def _cov(c: Candidate) -> float:
    try:
        m = (c.extra or {}).get("_match") or {}
        return float(m.get("coverage") or 0.0)
    except (TypeError, ValueError, AttributeError):
        return 0.0


def _support_int(c: Candidate, k: str, default: int = 0) -> int:
    try:
        return int((c.extra or {}).get(k) or default)
    except (TypeError, ValueError, AttributeError):
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _query_token_count(text: str) -> int:
    try:
        return len(re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]+", text or ""))
    except (TypeError, AttributeError):
        return 2


def _query_tokens(text: str) -> list[str]:
    try:
        return [t.lower() for t in re.findall(r"[A-Za-z]{2,}|[\u4e00-\u9fff]+", text or "")]
    except (TypeError, AttributeError):
        return []


def _infer_year_from_title(text: str) -> Optional[int]:
    try:
        match = _YEAR_IN_TITLE_RE.search(str(text or ""))
        return int(match.group(1)) if match else None
    except (ValueError, TypeError, AttributeError):
        return None


def _candidate_year(candidate: Candidate) -> Optional[int]:
    try:
        return int(candidate.year) if candidate.year not in (None, "") else None
    except (TypeError, ValueError, AttributeError):
        return None


def _candidate_media_type(candidate: Candidate) -> str:
    try:
        return str(getattr(candidate, "media_type", "") or "").strip().lower()
    except (TypeError, AttributeError):
        return ""


def _episode_score(candidate: Candidate) -> float:
    try:
        return float((candidate.extra or {}).get("_episode_score") or 0.0)
    except (TypeError, ValueError, AttributeError):
        return 0.0


def _build_query_profile(text: str) -> QueryProfile:
    tokens = _query_tokens(text)
    return QueryProfile(
        title=str(text or "").strip(),
        token_count=_query_token_count(text),
        tokens=tokens,
        collision_risky=bool(tokens and len(tokens) <= 3 and any(token in _COLLISION_TOKENS for token in tokens)),
    )


def _build_share_flow_signals(
    scores: List[Tuple[Candidate, float]],
    ctx: Optional[Dict[str, Any]],
    profile: QueryProfile,
) -> Optional[ShareFlowSignals]:
    if not ctx:
        return None
    best_candidate = scores[0][0]
    best = float(scores[0][1])
    selected_hints_count = _safe_int(ctx.get("selected_hints_count") or 1, 1)
    support_count = _support_int(best_candidate, "_support_count", 1)
    support_main = _support_int(best_candidate, "_support_main", 0)
    top1_support_count = _support_int(best_candidate, "_top1_support_count", 0)
    require_consensus = profile.token_count <= 2 or profile.collision_risky
    if bool(ctx.get("count_mismatch")) and selected_hints_count >= 2:
        require_consensus = True
    best_cov = _cov(best_candidate)
    if require_consensus and bool(ctx.get("has_main_hint")) and support_main >= 1 and best >= 0.90 and best_cov >= 0.70:
        require_consensus = False
    if require_consensus and selected_hints_count <= 1 and bool(ctx.get("has_main_hint")) and best >= 0.95 and best_cov >= 0.85:
        require_consensus = False
    return ShareFlowSignals(
        best=best,
        second_score=float(scores[1][1]) if len(scores) > 1 else 0.0,
        best_cov=best_cov,
        second_cov=_cov(scores[1][0]) if len(scores) > 1 else 0.0,
        selected_hints_count=selected_hints_count,
        has_main_hint=bool(ctx.get("has_main_hint")),
        force_media_type=str(ctx.get("force_media_type") or "").strip().lower(),
        standard_rate=_safe_float(ctx.get("standard_rate") or 0.0, 0.0),
        episode_count=_safe_int(ctx.get("episode_count") or 0, 0),
        episode_best_count=_safe_int(ctx.get("episode_best_count") or 0, 0),
        count_mismatch=bool(ctx.get("count_mismatch")),
        query_year=_safe_int(ctx.get("query_year"), 0) if ctx.get("query_year") not in (None, "") else None,
        support_count=support_count,
        support_weight=_support_int(best_candidate, "_support_weight", support_count),
        support_main=support_main,
        top1_support_count=top1_support_count,
        top1_support_weight=_support_int(best_candidate, "_top1_support_weight", top1_support_count),
        top1_support_main=_support_int(best_candidate, "_top1_support_main", 0),
        require_consensus=require_consensus,
        effective_support=top1_support_count if top1_support_count > 0 else support_count,
        effective_weight=_support_int(best_candidate, "_top1_support_weight", top1_support_count)
        if top1_support_count > 0
        else _support_int(best_candidate, "_support_weight", support_count),
        effective_main=_support_int(best_candidate, "_top1_support_main", 0) if top1_support_count > 0 else support_main,
        media_type=_candidate_media_type(best_candidate),
        candidate_year=_candidate_year(best_candidate),
        title_year=_infer_year_from_title(getattr(best_candidate, "title", "")),
        episode_score=_episode_score(best_candidate),
    )


def count_mismatch_guard(share_flow: ShareFlowSignals, profile: QueryProfile) -> bool:
    del profile
    return share_flow.count_mismatch and (share_flow.best < 0.92 or share_flow.best_cov < 0.80)


def query_year_guard(share_flow: ShareFlowSignals, profile: QueryProfile) -> bool:
    del profile
    if share_flow.query_year and share_flow.candidate_year is None:
        if share_flow.title_year and share_flow.title_year != share_flow.query_year:
            return share_flow.best < 0.96 or share_flow.best_cov < 0.90
        return share_flow.best < 0.95 or share_flow.best_cov < 0.90
    if share_flow.query_year and share_flow.candidate_year and abs(share_flow.query_year - share_flow.candidate_year) >= 2:
        return share_flow.best < 0.90 or share_flow.best_cov < 0.80
    return False


def consensus_guard(share_flow: ShareFlowSignals, profile: QueryProfile) -> bool:
    del profile
    if share_flow.selected_hints_count < 2 or not share_flow.require_consensus:
        return False
    if share_flow.effective_support < 2 and not (share_flow.best >= 0.97 and share_flow.best_cov >= 0.92):
        return True
    return share_flow.has_main_hint and share_flow.effective_main <= 0


def main_hint_guard(share_flow: ShareFlowSignals, profile: QueryProfile) -> bool:
    del profile
    if (
        share_flow.selected_hints_count >= 2
        and not share_flow.require_consensus
        and share_flow.has_main_hint
        and share_flow.support_main <= 0
        and (share_flow.best < 0.93 or share_flow.best_cov < 0.80)
    ):
        return True
    if share_flow.has_main_hint:
        min_weight = 2 if share_flow.require_consensus and share_flow.selected_hints_count >= 2 else 1
        if share_flow.effective_weight < min_weight:
            return True
    weak_only = (share_flow.has_main_hint and share_flow.support_main <= 0) or (
        not share_flow.has_main_hint and share_flow.support_main <= 0 and share_flow.selected_hints_count >= 2
    )
    return weak_only and share_flow.best < 0.86


def media_type_guard(share_flow: ShareFlowSignals, profile: QueryProfile) -> bool:
    del profile
    return share_flow.force_media_type == "tv" and share_flow.media_type == "movie"


def ambiguity_guard(share_flow: ShareFlowSignals, profile: QueryProfile) -> bool:
    if profile.token_count <= 1 and (share_flow.best < 0.93 or share_flow.best_cov < 0.90):
        return True
    return profile.collision_risky and (share_flow.best < 0.95 or share_flow.best_cov < 0.92)


SHARE_FLOW_BLOCK_GATES: tuple[ShareFlowGate, ...] = (
    count_mismatch_guard,
    query_year_guard,
    consensus_guard,
    main_hint_guard,
    media_type_guard,
    ambiguity_guard,
)


def collect_share_flow_gate_trace(
    share_flow: Optional[ShareFlowSignals],
    profile: QueryProfile,
) -> dict[str, list[str] | str | None]:
    if not share_flow:
        return {"evaluated_gates": [], "blocked_by": None}
    evaluated_gates: list[str] = []
    blocked_by: str | None = None
    for gate in SHARE_FLOW_BLOCK_GATES:
        evaluated_gates.append(gate.__name__)
        if gate(share_flow, profile):
            blocked_by = gate.__name__
            break
    return {"evaluated_gates": evaluated_gates, "blocked_by": blocked_by}


def _should_block_share_flow_candidate(
    scores: List[Tuple[Candidate, float]],
    *,
    share_flow: Optional[ShareFlowSignals],
    profile: QueryProfile,
) -> bool:
    del scores
    if not share_flow:
        return False
    for gate in SHARE_FLOW_BLOCK_GATES:
        if gate(share_flow, profile):
            return True
    return False


def _allow_share_flow_fast_path(
    scores: List[Tuple[Candidate, float]],
    *,
    share_flow: Optional[ShareFlowSignals],
    profile: QueryProfile,
) -> Optional[bool]:
    if not share_flow or len(scores) <= 1:
        return None
    gap = share_flow.best - share_flow.second_score
    cov_gap = share_flow.best_cov - share_flow.second_cov
    if share_flow.selected_hints_count >= 2 and not profile.collision_risky:
        if share_flow.effective_support >= 2 and share_flow.best >= 0.81 and share_flow.best_cov >= 0.62 and (gap >= 0.02 or cov_gap >= 0.08):
            return True
        if share_flow.effective_support >= 3 and share_flow.best >= 0.78 and share_flow.best_cov >= 0.58 and gap >= 0.0:
            return True
    if share_flow.has_main_hint and share_flow.effective_main >= 1 and not profile.collision_risky:
        if share_flow.best >= 0.83 and share_flow.best_cov >= 0.65 and gap >= 0.02:
            return True
        if share_flow.best >= 0.78 and share_flow.best_cov >= 0.95 and gap >= 0.10:
            return True
    episode_cov = float(share_flow.episode_best_count) / float(share_flow.episode_count) if share_flow.episode_count > 0 else 0.0
    if (
        share_flow.media_type == "tv"
        and share_flow.standard_rate >= 0.90
        and share_flow.episode_count >= 3
        and episode_cov >= 0.75
        and share_flow.episode_score >= 0.45
        and share_flow.best >= 0.80
        and share_flow.best_cov >= 0.55
        and gap >= 0.03
    ):
        return True
    return None


def _candidate_vote_count(candidate: Candidate) -> Any:
    return (candidate.extra or {}).get("vote_count") or candidate.vote_count or 0


def _allow_single_candidate_base_rule(candidate: Candidate, best: float) -> bool:
    vote_count = _safe_int(_candidate_vote_count(candidate), 0)
    best_cov = _cov(candidate)
    if best >= 0.82 and best_cov >= 0.55:
        return True
    if best >= 0.78 and best_cov >= 0.65:
        return True
    if best >= 0.70 and vote_count >= 1500 and best_cov >= 0.35:
        return True
    return False


def _allow_multi_candidate_gap_rule(best: float, second: float, best_cov: float) -> Optional[bool]:
    gap = best - second
    if best_cov < 0.45:
        return False
    if best >= 0.86 and gap >= 0.08 and best_cov >= 0.65:
        return True
    if best >= 0.82 and best_cov >= 0.90 and gap >= 0.03:
        return True
    return None


def _allow_vote_prior_gap_rule(scores: List[Tuple[Candidate, float]], best: float, second: float, best_cov: float) -> Optional[bool]:
    if not (best >= 0.82 and (best - second) >= 0.06 and best_cov >= 0.60):
        return None
    try:
        vote_a = float(_candidate_vote_count(scores[0][0]))
        vote_b = float(_candidate_vote_count(scores[1][0]))
    except (TypeError, ValueError, AttributeError):
        return None
    if vote_a >= 4 * max(1.0, vote_b) or (vote_a - vote_b >= 500):
        return True
    return None


def _allow_base_rules(scores: List[Tuple[Candidate, float]]) -> Optional[bool]:
    best_candidate, best_score = scores[0]
    best = float(best_score)
    if len(scores) == 1:
        return _allow_single_candidate_base_rule(best_candidate, best)
    second = float(scores[1][1])
    best_cov = _cov(best_candidate)
    gap_rule = _allow_multi_candidate_gap_rule(best, second, best_cov)
    if gap_rule is not None:
        return gap_rule
    return _allow_vote_prior_gap_rule(scores, best, second, best_cov)


def _tie_break_features(candidate: Candidate, *, query_year: Optional[int]) -> tuple[int, float, int, float]:
    extra = getattr(candidate, "extra", None) or {}
    candidate_year = _candidate_year(candidate)
    year_diff = abs(candidate_year - query_year) if (query_year and candidate_year) else 999
    episode_score = float(extra.get("_episode_score", 0.0) or 0.0)
    vote_count = extra.get("vote_count", getattr(candidate, "vote_count", 0) or 0)
    popularity = extra.get("popularity", getattr(candidate, "popularity", 0.0) or 0.0)
    return (int(year_diff), -float(episode_score), -int(vote_count), -float(popularity))


def _resolve_perfect_tie(scores: List[Tuple[Candidate, float]], *, query_year: Optional[int]) -> bool:
    if len(scores) < 2:
        return False
    best = float(scores[0][1])
    best_cov = _cov(scores[0][0])
    second_cov = _cov(scores[1][0])
    if best < 0.985 or best_cov < 0.80:
        return False
    try:
        top_score = float(scores[0][1])
        second_score = float(scores[1][1])
        if abs(top_score - second_score) >= 0.002 or abs(best_cov - second_cov) >= 0.01:
            return False
        first = _tie_break_features(scores[0][0], query_year=query_year)
        second = _tie_break_features(scores[1][0], query_year=query_year)
    except (TypeError, ValueError, AttributeError):
        return False
    return first < second if first != second else False


def should_auto_pick(scores: List[Tuple[Candidate, float]], *, ctx: Optional[Dict[str, Any]] = None) -> bool:
    """Decide whether to auto-pick the best TMDB candidate."""

    if not scores:
        return False
    scores = sorted(scores, key=lambda item: item[1], reverse=True)
    q_title = str((ctx or {}).get("query_title") or "").strip()
    profile = _build_query_profile(q_title)
    share_flow = _build_share_flow_signals(scores, ctx, profile)
    if _should_block_share_flow_candidate(scores, share_flow=share_flow, profile=profile):
        return False
    fast_path = _allow_share_flow_fast_path(scores, share_flow=share_flow, profile=profile)
    if fast_path is not None:
        return fast_path
    base_pick = _allow_base_rules(scores)
    if base_pick is not None:
        return base_pick
    return _resolve_perfect_tie(scores, query_year=share_flow.query_year if share_flow else None)
