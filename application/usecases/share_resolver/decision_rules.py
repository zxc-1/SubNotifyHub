from __future__ import annotations

from core.logging import get_biz_logger_adapter

from .decision_policy import (
    _COLLISION_TOKENS,
    SingleCandidateUpgradeResult,
    _episode_aware_fastpass,
    _get_coverage,
    _infer_year_from_title,
    _is_collision_risky,
    _maybe_apply_strong_eq,
    _maybe_enable_weak_single_auto_subscribe,
    _maybe_fill_top_year_and_repick,
    _maybe_rescore_top_candidates,
    _mk_scored_candidates,
    _score_eff,
    _single_candidate_auto_upgrade,
)
from .decision_ports import _tmdb_matcher, tmdb_detail_safe
from .decision_result import (
    _apply_auto_strength_rules,
    _apply_evidence_gate,
    _build_auto_pick_context,
    _build_decision_result,
    _compute_auto_metrics,
    _empty_decision_result,
    _pick_auto_candidate,
    _resolve_decision_name,
    _ui_candidate_count,
)
from .flow_types import build_candidate_decision_payload

logger = get_biz_logger_adapter(__name__)


def _run_initial_decision_rules(
    *,
    cands_all,
    q_title,
    q_year,
    used_title,
    used_year,
    used_mt,
    used_season,
    force_mt,
    has_main_hint,
    selected_hints_count,
    cands_show_count,
    evidence_level,
    standard_rate,
    episode_set,
    episode_best_files,
    episode_dup_count,
    count_mismatch,
    tmdb_matcher_factory=None,
):
    tmdb_matcher_factory = tmdb_matcher_factory or _tmdb_matcher

    try:
        ev_level = int(evidence_level)
    except (ValueError, TypeError) as exc:
        logger.detail(f"证据等级解析失败（使用默认值 2） - value={evidence_level}, 原因={type(exc).__name__}")
        ev_level = 2

    force_mt = str(force_mt or "").strip().lower() or None
    ctx = _build_auto_pick_context(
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
    ui_n = _ui_candidate_count(cands_show_count, cands_all)
    ok_pick = tmdb_matcher_factory().should_auto_pick(_mk_scored_candidates(cands_all), ctx=ctx)
    if not ok_pick:
        ok_pick = _episode_aware_fastpass(
            cands_all=cands_all,
            used_season=used_season,
            ev_level=ev_level,
            count_mismatch=count_mismatch,
            standard_rate=standard_rate,
            episode_set=episode_set,
            episode_best_files=episode_best_files,
        )

    strong_eq = _maybe_apply_strong_eq(
        cands_all=cands_all,
        ev_level=ev_level,
        ui_n=ui_n,
        q_year=q_year,
        used_year=used_year,
        used_mt=used_mt,
        force_mt=force_mt,
        used_season=used_season,
    )
    decision_code = "AUTO_BIND_STRONG_EQ" if strong_eq else ""
    if strong_eq:
        ok_pick = True

    weak_single_auto_sub = _maybe_enable_weak_single_auto_subscribe(
        ok_pick=ok_pick,
        ui_n=ui_n,
        cands_all=cands_all,
        ev_level=ev_level,
    )
    if weak_single_auto_sub:
        ok_pick = True
        decision_code = decision_code or "AUTO_SUBSCRIBE_WEAK_SINGLE"

    return ev_level, force_mt, ctx, ui_n, ok_pick, decision_code, strong_eq, weak_single_auto_sub


def run_initial_decision_rules(**kwargs):
    return _run_initial_decision_rules(**kwargs)


async def decide_best_candidate(**kwargs):
    cands_all = kwargs["cands_all"]
    q_title = kwargs["q_title"]
    q_year = kwargs["q_year"]
    used_title = kwargs["used_title"]
    used_year = kwargs["used_year"]
    used_mt = kwargs["used_mt"]
    used_season = kwargs["used_season"]
    force_mt = kwargs["force_mt"]
    has_main_hint = kwargs["has_main_hint"]
    selected_hints_count = kwargs["selected_hints_count"]
    cands_show_count = kwargs.get("cands_show_count")
    evidence_level = kwargs.get("evidence_level", 2)
    evidence_level_desc = kwargs.get("evidence_level_desc")
    standard_rate = kwargs.get("standard_rate", 0.0)
    episode_set = kwargs.get("episode_set")
    episode_best_files = kwargs.get("episode_best_files")
    episode_dup_count = kwargs.get("episode_dup_count", 0)
    count_mismatch = kwargs.get("count_mismatch", False)
    tmdb_matcher_factory = kwargs.get("tmdb_matcher_factory", _tmdb_matcher)
    tmdb_detail_fetcher = kwargs.get("tmdb_detail_fetcher", tmdb_detail_safe)

    if not isinstance(cands_all, list) or not cands_all:
        payload = _empty_decision_result(cands_all)
    else:
        ev_level, force_mt, ctx, ui_n, ok_pick, decision_code, strong_eq, weak_single_auto_sub = _run_initial_decision_rules(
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
            tmdb_matcher_factory=tmdb_matcher_factory,
        )
        ok_pick = await _maybe_fill_top_year_and_repick(
            ok_pick=ok_pick,
            q_year=q_year,
            cands_all=cands_all,
            ctx=ctx,
            tmdb_matcher_factory=tmdb_matcher_factory,
            tmdb_detail_fetcher=tmdb_detail_fetcher,
        )
        cands_all, ok_pick = await _maybe_rescore_top_candidates(
            cands_all=cands_all,
            q_title=q_title,
            q_year=q_year,
            ctx=ctx,
            ok_pick=ok_pick,
            tmdb_matcher_factory=tmdb_matcher_factory,
            tmdb_detail_fetcher=tmdb_detail_fetcher,
        )
        picked = _pick_auto_candidate(ok_pick=ok_pick, cands_all=cands_all)
        if not picked or not picked.get("tmdb_id"):
            payload = _empty_decision_result(cands_all)
        else:
            auto_score, auto_cov, auto_gap, auto_year = _compute_auto_metrics(
                picked=picked,
                cands_all=cands_all,
            )
            auto_strength = _apply_auto_strength_rules(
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
            if auto_strength == "weak" and len(cands_all) == 1 and has_main_hint:
                upgrade_result = await _single_candidate_auto_upgrade(
                    picked=picked,
                    cands_all=cands_all,
                    q_title=q_title,
                    used_title=used_title,
                    q_year=q_year,
                    force_mt=force_mt,
                    has_main_hint=has_main_hint,
                    current_score=auto_score,
                    current_cov=auto_cov,
                    current_gap=auto_gap,
                    tmdb_matcher_factory=tmdb_matcher_factory,
                    tmdb_detail_fetcher=tmdb_detail_fetcher,
                )
                auto_score = upgrade_result.auto_score
                auto_cov = upgrade_result.auto_cov
                auto_gap = upgrade_result.auto_gap
                if upgrade_result.upgraded:
                    auto_strength = "strong"
            ok_pick, picked, auto_strength, auto_score, auto_cov, auto_gap, gated = _apply_evidence_gate(
                ok_pick=ok_pick,
                picked=picked,
                auto_strength=auto_strength,
                auto_score=auto_score,
                auto_cov=auto_cov,
                auto_gap=auto_gap,
                evidence_level=ev_level,
                strong_eq=strong_eq,
                cands_all=cands_all,
            )
            decision = _resolve_decision_name(
                ok_pick=ok_pick,
                picked=picked,
                auto_strength=auto_strength,
                ui_n=ui_n,
            )
            payload = _build_decision_result(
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
                evidence_level=ev_level,
                evidence_level_desc=evidence_level_desc,
            )

    return build_candidate_decision_payload(**payload)


__all__ = [
    "SingleCandidateUpgradeResult",
    "_COLLISION_TOKENS",
    "_get_coverage",
    "_infer_year_from_title",
    "_is_collision_risky",
    "_score_eff",
    "decide_best_candidate",
    "run_initial_decision_rules",
]
