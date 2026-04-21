"""Decision stage for share->TMDB resolver (stage ⑤).

Given merged candidate lists, decide whether we can auto-pick, and whether the
binding should be persisted as strong or weak.

This module does not touch database persistence.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple, cast

from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger_adapter
from domain.tmdb_match.autopick import should_auto_pick as local_should_auto_pick
from domain.tmdb_match.scoring import score_candidate_meta as local_score_candidate_meta

from .gateways import tmdb_detail_safe
from .ports_access import tmdb

logger = get_biz_logger_adapter(__name__)

if TYPE_CHECKING:
    from .decision_rules import SingleCandidateUpgradeResult
    from .pre_resolve_support import CandidateShim


class _LocalDecisionTmdbMatcher:
    """轻量本地 matcher，仅兜底 decide 阶段的纯计算能力。"""

    def score_candidate_meta(
        self,
        query_title: str,
        query_year: Optional[int],
        cand: Any,
        *,
        idf: Optional[Dict[str, float]] = None,
    ) -> tuple[float, float, str]:
        return local_score_candidate_meta(query_title, query_year, cand, idf=idf)

    def should_auto_pick(self, scores: list[tuple[Any, float]], *, ctx: Optional[Dict[str, Any]] = None) -> bool:
        return bool(local_should_auto_pick(scores, ctx=ctx))


_LOCAL_DECISION_TMDB = _LocalDecisionTmdbMatcher()


def _resolve_tmdb_matcher():
    try:
        return tmdb()
    except ConfigurationError:
        logger.warn_once(
            "share resolver 决策阶段未注入 TMDB matcher，已降级到本地轻量 matcher；不会触发外部 I/O。",
            key="share_resolver_decide_local_tmdb_matcher_fallback",
        )
        return _LOCAL_DECISION_TMDB


def _decision_rules_module():
    return cast(Any, import_module("application.usecases.share_resolver.decision_rules"))


def _pre_resolve_support_module():
    return import_module("application.usecases.share_resolver.pre_resolve_support")


_DECISION_RULES_EXPORTS = {
    "_COLLISION_TOKENS",
    "SingleCandidateUpgradeResult",
    "_infer_year_from_title",
    "_get_coverage",
    "_score_eff",
    "_is_collision_risky",
    "tmdb_detail_safe",
    "tmdb",
}
_PRE_RESOLVE_SUPPORT_EXPORTS = {
    "CandidateShim",
}


def __getattr__(name: str):
    if name in _DECISION_RULES_EXPORTS:
        return getattr(_decision_rules_module(), name)
    if name in _PRE_RESOLVE_SUPPORT_EXPORTS:
        return getattr(_pre_resolve_support_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> List[str]:
    return sorted(set(globals()) | _DECISION_RULES_EXPORTS | _PRE_RESOLVE_SUPPORT_EXPORTS)


def _episode_aware_fastpass(
    cands_all: List[Dict[str, Any]],
    used_season: Optional[int],
    ev_level: int,
    count_mismatch: bool,
    standard_rate: float,
    episode_set: Optional[List[int]],
    episode_best_files: Optional[List[Dict[str, Any]]],
) -> bool:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    mod = _decision_rules_module()
    return mod._episode_aware_fastpass(
        cands_all=cands_all,
        used_season=used_season,
        ev_level=ev_level,
        count_mismatch=count_mismatch,
        standard_rate=standard_rate,
        episode_set=episode_set,
        episode_best_files=episode_best_files,
    )


async def _single_candidate_auto_upgrade(
    picked: Dict[str, Any],
    cands_all: List[Dict[str, Any]],
    q_title: str,
    used_title: str,
    q_year: Optional[int],
    force_mt: Optional[str],
    has_main_hint: bool,
    current_score: float,
    current_cov: float,
    current_gap: float,
) -> "SingleCandidateUpgradeResult":
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    mod = _decision_rules_module()
    return await mod._single_candidate_auto_upgrade(
        picked=picked,
        cands_all=cands_all,
        q_title=q_title,
        used_title=used_title,
        q_year=q_year,
        force_mt=force_mt,
        has_main_hint=has_main_hint,
        current_score=current_score,
        current_cov=current_cov,
        current_gap=current_gap,
        tmdb_matcher_factory=_resolve_tmdb_matcher,
        tmdb_detail_fetcher=tmdb_detail_safe,
    )


def _empty_decision_result(cands_all: List[Dict[str, Any]]) -> Dict[str, Any]:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    return _decision_rules_module()._empty_decision_result(cands_all)


def _mk_scored_candidates(cs: List[Dict[str, Any]]) -> List[Tuple["CandidateShim", float]]:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    return _decision_rules_module()._mk_scored_candidates(cs)


def _build_auto_pick_context(
    *,
    q_title: str,
    used_title: str,
    q_year: Optional[int],
    force_mt: Optional[str],
    selected_hints_count: int,
    has_main_hint: bool,
    standard_rate: float,
    episode_set: Optional[List[int]],
    episode_best_files: Optional[List[Dict[str, Any]]],
    episode_dup_count: int,
    count_mismatch: bool,
) -> Dict[str, Any]:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    return _decision_rules_module()._build_auto_pick_context(
        q_title=q_title,
        used_title=used_title,
        q_year=q_year,
        force_mt=force_mt,
        selected_hints_count=selected_hints_count,
        has_main_hint=has_main_hint,
        standard_rate=standard_rate,
        episode_set=episode_set,
        episode_best_files=episode_best_files,
        episode_dup_count=episode_dup_count,
        count_mismatch=count_mismatch,
    )


def _ui_candidate_count(
    cands_show_count: Optional[int],
    cands_all: List[Dict[str, Any]],
) -> int:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    return _decision_rules_module()._ui_candidate_count(cands_show_count, cands_all)


def _maybe_apply_strong_eq(
    *,
    cands_all: List[Dict[str, Any]],
    ev_level: int,
    ui_n: int,
    q_year: Optional[int],
    used_year: Optional[int],
    used_mt: str,
    force_mt: Optional[str],
    used_season: Optional[int],
) -> bool:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    return _decision_rules_module()._maybe_apply_strong_eq(
        cands_all=cands_all,
        ev_level=ev_level,
        ui_n=ui_n,
        q_year=q_year,
        used_year=used_year,
        used_mt=used_mt,
        force_mt=force_mt,
        used_season=used_season,
    )


def _maybe_enable_weak_single_auto_subscribe(
    *,
    ok_pick: bool,
    ui_n: int,
    cands_all: List[Dict[str, Any]],
    ev_level: int,
) -> bool:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    return _decision_rules_module()._maybe_enable_weak_single_auto_subscribe(
        ok_pick=ok_pick,
        ui_n=ui_n,
        cands_all=cands_all,
        ev_level=ev_level,
    )


async def _maybe_fill_top_year_and_repick(
    *,
    ok_pick: bool,
    q_year: Optional[int],
    cands_all: List[Dict[str, Any]],
    ctx: Dict[str, Any],
) -> bool:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    mod = _decision_rules_module()
    return await mod._maybe_fill_top_year_and_repick(
        ok_pick=ok_pick,
        q_year=q_year,
        cands_all=cands_all,
        ctx=ctx,
        tmdb_matcher_factory=_resolve_tmdb_matcher,
        tmdb_detail_fetcher=tmdb_detail_safe,
    )


async def _maybe_rescore_top_candidates(
    *,
    cands_all: List[Dict[str, Any]],
    q_title: str,
    q_year: Optional[int],
    ctx: Dict[str, Any],
    ok_pick: bool,
) -> Tuple[List[Dict[str, Any]], bool]:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    mod = _decision_rules_module()
    return await mod._maybe_rescore_top_candidates(
        cands_all=cands_all,
        q_title=q_title,
        q_year=q_year,
        ctx=ctx,
        ok_pick=ok_pick,
        tmdb_matcher_factory=_resolve_tmdb_matcher,
        tmdb_detail_fetcher=tmdb_detail_safe,
    )


def _pick_auto_candidate(
    *,
    ok_pick: bool,
    cands_all: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    return _decision_rules_module()._pick_auto_candidate(
        ok_pick=ok_pick,
        cands_all=cands_all,
    )


def _compute_auto_metrics(
    *,
    picked: Dict[str, Any],
    cands_all: List[Dict[str, Any]],
) -> Tuple[float, float, float, Optional[int]]:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    return _decision_rules_module()._compute_auto_metrics(
        picked=picked,
        cands_all=cands_all,
    )


def _apply_auto_strength_rules(
    *,
    ok_pick: bool,
    strong_eq: bool,
    weak_single_auto_sub: bool,
    cands_all: List[Dict[str, Any]],
    q_title: str,
    used_title: str,
    q_year: Optional[int],
    auto_year: Optional[int],
    force_mt: Optional[str],
    picked: Dict[str, Any],
    auto_gap: float,
) -> str:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    return _decision_rules_module()._apply_auto_strength_rules(
        ok_pick=ok_pick,
        strong_eq=strong_eq,
        weak_single_auto_sub=weak_single_auto_sub,
        cands_all=cands_all,
        q_title=q_title,
        used_title=used_title,
        q_year=q_year,
        auto_year=auto_year,
        force_mt=force_mt,
        picked=picked,
        auto_gap=auto_gap,
    )


def _apply_evidence_gate(
    *,
    ok_pick: bool,
    picked: Optional[Dict[str, Any]],
    auto_strength: str,
    auto_score: float,
    auto_cov: float,
    auto_gap: float,
    evidence_level: int,
    strong_eq: bool,
    cands_all: List[Dict[str, Any]],
) -> Tuple[bool, Optional[Dict[str, Any]], str, float, float, float, bool]:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    return _decision_rules_module()._apply_evidence_gate(
        ok_pick=ok_pick,
        picked=picked,
        auto_strength=auto_strength,
        auto_score=auto_score,
        auto_cov=auto_cov,
        auto_gap=auto_gap,
        evidence_level=evidence_level,
        strong_eq=strong_eq,
        cands_all=cands_all,
    )


def _resolve_decision_name(
    *,
    ok_pick: bool,
    picked: Optional[Dict[str, Any]],
    auto_strength: str,
    ui_n: int,
) -> str:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    return _decision_rules_module()._resolve_decision_name(
        ok_pick=ok_pick,
        picked=picked,
        auto_strength=auto_strength,
        ui_n=ui_n,
    )


def _run_initial_decision_rules(
    *,
    cands_all: List[Dict[str, Any]],
    q_title: str,
    q_year: Optional[int],
    used_title: str,
    used_year: Optional[int],
    used_mt: str,
    used_season: Optional[int],
    force_mt: Optional[str],
    has_main_hint: bool,
    selected_hints_count: int,
    cands_show_count: Optional[int],
    evidence_level: int,
    standard_rate: float,
    episode_set: Optional[List[int]],
    episode_best_files: Optional[List[Dict[str, Any]]],
    episode_dup_count: int,
    count_mismatch: bool,
) -> Tuple[int, Optional[str], Dict[str, Any], int, bool, str, bool, bool]:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    mod = _decision_rules_module()
    return mod.run_initial_decision_rules(
        cands_all=cands_all,
        q_title=q_title,
        q_year=q_year,
        used_title=used_title,
        used_year=used_year,
        used_mt=used_mt,
        used_season=used_season,
        force_mt=force_mt,
        has_main_hint=has_main_hint,
        selected_hints_count=selected_hints_count,
        cands_show_count=cands_show_count,
        evidence_level=evidence_level,
        standard_rate=standard_rate,
        episode_set=episode_set,
        episode_best_files=episode_best_files,
        episode_dup_count=episode_dup_count,
        count_mismatch=count_mismatch,
        tmdb_matcher_factory=_resolve_tmdb_matcher,
    )


def _build_decision_result(
    *,
    ok_pick: bool,
    picked: Optional[Dict[str, Any]],
    auto_strength: str,
    decision: str,
    decision_code: str,
    cands_all: List[Dict[str, Any]],
    auto_score: float,
    auto_cov: float,
    auto_gap: float,
    gated: bool,
    evidence_level: int,
    evidence_level_desc: Optional[str],
) -> Dict[str, Any]:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    return _decision_rules_module()._build_decision_result(
        ok_pick=ok_pick,
        picked=picked,
        auto_strength=auto_strength,
        decision=decision,
        decision_code=decision_code,
        cands_all=cands_all,
        auto_score=auto_score,
        auto_cov=auto_cov,
        auto_gap=auto_gap,
        gated=gated,
        evidence_level=evidence_level,
        evidence_level_desc=evidence_level_desc,
    )


async def _decide_best_candidate_impl(
    *,
    cands_all: List[Dict[str, Any]],
    q_title: str,
    q_year: Optional[int],
    used_title: str,
    used_year: Optional[int],
    used_mt: str,
    used_season: Optional[int],
    force_mt: Optional[str],
    has_main_hint: bool,
    selected_hints_count: int,
    # UI filtered candidate count (optional): used for single-candidate weak auto-subscribe
    cands_show_count: Optional[int] = None,
    evidence_level: int = 2,
    evidence_level_desc: Optional[str] = None,
    # group/batch evidence signals (optional)
    standard_rate: float = 0.0,
    episode_set: Optional[List[int]] = None,
    episode_best_files: Optional[List[Dict[str, Any]]] = None,
    episode_dup_count: int = 0,
    count_mismatch: bool = False,
) -> Dict[str, Any]:
    """兼容旧私有入口，实际逻辑委托给 decision_rules。"""
    mod = _decision_rules_module()
    return await mod.decide_best_candidate(
        cands_all=cands_all,
        q_title=q_title,
        q_year=q_year,
        used_title=used_title,
        used_year=used_year,
        used_mt=used_mt,
        used_season=used_season,
        force_mt=force_mt,
        has_main_hint=has_main_hint,
        selected_hints_count=selected_hints_count,
        cands_show_count=cands_show_count,
        evidence_level=evidence_level,
        evidence_level_desc=evidence_level_desc,
        standard_rate=standard_rate,
        episode_set=episode_set,
        episode_best_files=episode_best_files,
        episode_dup_count=episode_dup_count,
        count_mismatch=count_mismatch,
        tmdb_matcher_factory=_resolve_tmdb_matcher,
        tmdb_detail_fetcher=tmdb_detail_safe,
    )


async def decide_best_candidate(
    *,
    cands_all: List[Dict[str, Any]],
    q_title: str,
    q_year: Optional[int],
    used_title: str,
    used_year: Optional[int],
    used_mt: str,
    used_season: Optional[int],
    force_mt: Optional[str],
    has_main_hint: bool,
    selected_hints_count: int,
    cands_show_count: Optional[int] = None,
    evidence_level: int = 2,
    evidence_level_desc: Optional[str] = None,
    standard_rate: float = 0.0,
    episode_set: Optional[List[int]] = None,
    episode_best_files: Optional[List[Dict[str, Any]]] = None,
    episode_dup_count: int = 0,
    count_mismatch: bool = False,
) -> Dict[str, Any]:
    mod = _decision_rules_module()
    return await mod.decide_best_candidate(
        cands_all=cands_all,
        q_title=q_title,
        q_year=q_year,
        used_title=used_title,
        used_year=used_year,
        used_mt=used_mt,
        used_season=used_season,
        force_mt=force_mt,
        has_main_hint=has_main_hint,
        selected_hints_count=selected_hints_count,
        cands_show_count=cands_show_count,
        evidence_level=evidence_level,
        evidence_level_desc=evidence_level_desc,
        standard_rate=standard_rate,
        episode_set=episode_set,
        episode_best_files=episode_best_files,
        episode_dup_count=episode_dup_count,
        count_mismatch=count_mismatch,
        tmdb_matcher_factory=_resolve_tmdb_matcher,
        tmdb_detail_fetcher=tmdb_detail_safe,
    )
