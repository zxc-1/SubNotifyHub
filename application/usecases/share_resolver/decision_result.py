from __future__ import annotations

from core.logging import get_biz_logger_adapter
from core.suppress import safe_int

from .constants import (
    DECIDE_EVIDENCE_GATE_LEVEL,
    DECIDE_STRENGTH_MANY_CANDIDATES,
    DECIDE_STRENGTH_MANY_CANDIDATES_MIN_GAP,
    DECIDE_STRENGTH_MAX_YEAR_DIFF,
    DECIDE_STRENGTH_SHORT_TITLE_MAX_LEN,
)
from .decision_policy import _infer_year_from_title
from .decision_result_builder import (
    build_decision_result as _build_decision_result,
)
from .decision_result_builder import (
    empty_decision_result as _empty_decision_result,
)

logger = get_biz_logger_adapter(__name__)


def _safe_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _build_auto_pick_context(
    *,
    q_title,
    used_title,
    q_year,
    force_mt,
    selected_hints_count,
    has_main_hint,
    standard_rate,
    episode_set,
    episode_best_files,
    episode_dup_count,
    count_mismatch,
):
    selected_count = safe_int(selected_hints_count, default=0) or 0
    dup_count = safe_int(episode_dup_count, default=0) or 0
    return {
        "selected_hints_count": selected_count,
        "has_main_hint": bool(has_main_hint),
        "require_consensus": bool(selected_count >= 2),
        "force_media_type": force_mt,
        "query_title": (q_title or used_title or "").strip(),
        "query_year": q_year,
        "standard_rate": _safe_float(standard_rate),
        "episode_count": int(len(episode_set or []) if episode_set is not None else 0),
        "episode_best_count": int(len(episode_best_files or []) if episode_best_files is not None else 0),
        "episode_dup_count": dup_count,
        "count_mismatch": bool(count_mismatch),
    }


def _ui_candidate_count(cands_show_count, cands_all):
    try:
        return int(cands_show_count) if cands_show_count is not None else int(len(cands_all or []))
    except (TypeError, ValueError):
        return int(len(cands_all or []))


def _pick_auto_candidate(
    *,
    ok_pick,
    cands_all,
):
    if (not ok_pick) or (not cands_all):
        return None

    best_c = cands_all[0]
    return {k: best_c.get(k) for k in ("tmdb_id", "title", "year", "media_type", "score", "coverage", "rating", "vote_count", "gap")}


def _compute_auto_metrics(
    *,
    picked,
    cands_all,
):
    auto_score = _safe_float(picked.get("score") or 0.0)
    auto_cov = _safe_float(picked.get("coverage") or 0.0) if picked.get("coverage") is not None else 0.0
    auto_gap = _safe_float(picked.get("gap") or 0.0)
    auto_year = safe_int(picked.get("year")) or _infer_year_from_title(str(picked.get("title") or ""))

    if auto_gap <= 0.0 and len(cands_all) > 1:
        auto_gap = _safe_float(cands_all[0].get("score") or 0.0) - _safe_float(cands_all[1].get("score") or 0.0)

    return auto_score, auto_cov, auto_gap, auto_year


def _base_auto_strength(*, ok_pick, strong_eq, weak_single_auto_sub):
    auto_strength = "strong" if ok_pick else "weak"
    if not ok_pick:
        return auto_strength
    if strong_eq:
        auto_strength = "medium"
    if weak_single_auto_sub:
        auto_strength = "weak"
    return auto_strength


def _auto_strength_year_is_weak(*, q_year, auto_year):
    if q_year is None:
        return False
    q_y = safe_int(q_year)
    auto_y = safe_int(auto_year)
    if q_y is None or auto_y is None:
        return True
    return abs(auto_y - q_y) >= DECIDE_STRENGTH_MAX_YEAR_DIFF


def _auto_strength_media_type_is_weak(*, force_mt, picked):
    return force_mt == "tv" and str(picked.get("media_type") or "").strip().lower() == "movie"


def _auto_strength_many_candidates_gap_is_weak(*, cands_all, auto_gap):
    return len(cands_all) >= DECIDE_STRENGTH_MANY_CANDIDATES and _safe_float(auto_gap) < DECIDE_STRENGTH_MANY_CANDIDATES_MIN_GAP


def _auto_strength_short_query_is_weak(*, q_title, used_title):
    q_eff = str((q_title or used_title or "")).strip()
    return len(q_eff) <= DECIDE_STRENGTH_SHORT_TITLE_MAX_LEN


def _should_downgrade_auto_strength(*, cands_all, q_title, used_title, q_year, auto_year, force_mt, picked, auto_gap):
    if len(cands_all) <= 1:
        return True
    if _auto_strength_year_is_weak(q_year=q_year, auto_year=auto_year):
        return True
    if _auto_strength_media_type_is_weak(force_mt=force_mt, picked=picked):
        return True
    if _auto_strength_many_candidates_gap_is_weak(cands_all=cands_all, auto_gap=auto_gap):
        return True
    return _auto_strength_short_query_is_weak(q_title=q_title, used_title=used_title)


def _apply_auto_strength_rules(
    *,
    ok_pick,
    strong_eq,
    weak_single_auto_sub,
    cands_all,
    q_title,
    used_title,
    q_year,
    auto_year,
    force_mt,
    picked,
    auto_gap,
):
    auto_strength = _base_auto_strength(ok_pick=ok_pick, strong_eq=strong_eq, weak_single_auto_sub=weak_single_auto_sub)
    if not ok_pick or strong_eq:
        return auto_strength

    if _should_downgrade_auto_strength(
        cands_all=cands_all,
        q_title=q_title,
        used_title=used_title,
        q_year=q_year,
        auto_year=auto_year,
        force_mt=force_mt,
        picked=picked,
        auto_gap=auto_gap,
    ):
        auto_strength = "weak"
    return auto_strength


def _apply_evidence_gate(
    *,
    ok_pick,
    picked,
    auto_strength,
    auto_score,
    auto_cov,
    auto_gap,
    evidence_level,
    strong_eq,
    cands_all,
):
    if evidence_level > DECIDE_EVIDENCE_GATE_LEVEL or strong_eq:
        return ok_pick, picked, auto_strength, auto_score, auto_cov, auto_gap, False

    gated = True
    keep_single = bool(ok_pick and isinstance(picked, dict) and len(cands_all) == 1)
    if not keep_single:
        ok_pick = False
        picked = None
        auto_score = 0.0
        auto_cov = 0.0
        auto_gap = 0.0
    return ok_pick, picked, "weak", auto_score, auto_cov, auto_gap, gated


def _resolve_decision_name(
    *,
    ok_pick,
    picked,
    auto_strength,
    ui_n,
):
    try:
        if bool(ok_pick) and isinstance(picked, dict) and int(picked.get("tmdb_id") or 0) > 0:
            if auto_strength in {"strong", "medium"}:
                return "auto_bind"
            if auto_strength == "weak" and ui_n == 1:
                return "auto_subscribe_weak_single"
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：decision 枚举生成失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )
    return "need_manual_pick"


__all__ = [
    "_apply_auto_strength_rules",
    "_apply_evidence_gate",
    "_build_auto_pick_context",
    "_build_decision_result",
    "_compute_auto_metrics",
    "_empty_decision_result",
    "_pick_auto_candidate",
    "_resolve_decision_name",
    "_ui_candidate_count",
]
