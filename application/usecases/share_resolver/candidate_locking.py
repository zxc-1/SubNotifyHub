from __future__ import annotations

from importlib import import_module
from typing import Any

from .flow_types import ResolveShareState


def _safe_int_or_none(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def extract_locked_tid(cand_pack: dict[str, Any], *, logger: Any) -> int:
    try:
        if bool(cand_pack.get("locked")):
            return int(cand_pack.get("locked_tmdb_id") or 0)
    except Exception:
        logger.warn_once(
            "⚠️ 外部 ID 锁定信息解析失败：已降级为未锁定处理。建议：请检查 cand_pack.locked/locked_tmdb_id 字段类型与返回结构。",
            key="suppressed:share_resolver:locked_tid_parse",
            exc_info=True,
        )
    return 0


def extract_locked_candidate(state: ResolveShareState, cand_pack: dict[str, Any], *, logger: Any) -> dict[str, Any] | None:
    try:
        if state.cands_all and isinstance(state.cands_all[0], dict):
            return state.cands_all[0]
        if isinstance(cand_pack.get("picked"), dict):
            return cand_pack.get("picked")
    except Exception:
        logger.warn_once(
            "⚠️ 外部 ID 锁定候选提取失败：已降级继续（不影响主流程）。建议：请检查候选列表结构（cands_all/picked）是否符合预期。",
            key="suppressed:share_resolver:pk_lock_pick",
            exc_info=True,
        )
    return None


def _extract_locked_candidate_tid(pk_lock: dict[str, Any] | None, *, logger: Any) -> int | None:
    if not isinstance(pk_lock, dict):
        return None
    candidate_tid = _safe_int_or_none(pk_lock.get("tmdb_id"))
    if candidate_tid is None and pk_lock.get("tmdb_id") not in (None, ""):
        logger.warn_once(
            "⚠️ 外部 ID 锁定候选 TMDB ID 解析失败：已降级继续常规评分/人工确认。建议：请检查候选 tmdb_id 字段类型与返回结构。",
            key="suppressed:share_resolver:pk_lock_tid_parse",
        )
    return candidate_tid


def lock_rejected_by_type(locked_tid: int, pk_lock: dict[str, Any] | None, state: ResolveShareState, cand_pack: dict[str, Any], *, biz: Any) -> bool:
    lock_provider = str(cand_pack.get("lock_provider") or "").strip().lower()
    lock_stage = str(cand_pack.get("lock_stage") or "").strip()
    picked_mt = str((pk_lock or {}).get("media_type") or state.used_mt or "").strip().lower()
    forced = str(state.force_mt or "").strip().lower()
    if forced in {"tv", "movie"} and picked_mt in {"tv", "movie"} and picked_mt != forced:
        biz.warn(
            "⚠️ 外部 ID 锁定被拒绝：类型不匹配，将继续常规评分/人工确认。建议：如标题存在同名电影/剧集，请优先选择与强制类型一致的条目。",
            TMDBID=int(locked_tid),
            返回类型=picked_mt,
            强制类型=forced,
            Provider=lock_provider or None,
            锁定阶段=lock_stage or None,
        )
        return True
    if lock_provider.endswith("_suggest") or lock_provider in {"imdb_suggest", "douban_suggest"}:
        if (forced == "tv") or bool(state.tvish) or (state.season_hint_eff is not None):
            biz.warn(
                "⚠️ 外部 ID 锁定被拒绝：来源为 suggest（低可靠）且当前疑似剧集，将继续常规评分/人工确认。建议：如需自动锁定，请使用明确的 IMDb/TMDB/Douban ID。",
                TMDBID=int(locked_tid),
                Provider=lock_provider or None,
                锁定阶段=lock_stage or None,
            )
            return True
    return False


def _flow_candidate_helpers_module():
    return import_module("application.usecases.share_resolver.flow_candidate_helpers")


def locked_branch_payload(state: ResolveShareState, pk_lock: dict[str, Any], locked_tid: int) -> dict[str, Any]:
    return _flow_candidate_helpers_module().build_finalize_branch_payload(
        kind="persist",
        from_source="external_id_lock",
        used_title=str(pk_lock.get("title") or state.used_title or state.q_title or ""),
        used_year=(_safe_int_or_none(pk_lock.get("year")) if pk_lock.get("year") is not None else _safe_int_or_none(state.used_year)),
        used_mt=str(pk_lock.get("media_type") or state.used_mt or ""),
        used_season=state.used_season,
        cands_all=list(state.cands_all),
        cands_show=list(state.cands_show),
        picked=dict(pk_lock),
        ok_pick=True,
        auto_strength="strong",
        decision="",
        decision_code="",
        note="✅ 分享识别流程结束（外部 ID 锁定分支）",
        finish_tmdb_id=int(locked_tid),
        finish_media_type=str(pk_lock.get("media_type") or state.used_mt or ""),
    )


def external_lock_branch(
    state: ResolveShareState,
    cand_pack: dict[str, Any],
    *,
    biz: Any,
    logger: Any,
) -> dict[str, Any] | None:
    locked_tid = extract_locked_tid(cand_pack, logger=logger)
    if locked_tid <= 0:
        return None

    pk_lock = extract_locked_candidate(state, cand_pack, logger=logger)

    try:
        if lock_rejected_by_type(locked_tid, pk_lock, state, cand_pack, biz=biz):
            locked_tid = 0
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：外部 ID 锁定门禁检查失败（已忽略）。建议：如频繁出现请检查候选结构（pk_lock/lock_provider）。",
            key="suppressed:share_resolver:lock_gate",
            exc_info=True,
        )
    if pk_lock is None or _extract_locked_candidate_tid(pk_lock, logger=logger) != locked_tid:
        return None

    try:
        biz.ok(
            "外部 ID 锁定命中：跳过人工选择",
            TMDBID=int(locked_tid),
            类型=str(pk_lock.get("media_type") or state.used_mt),
            标题=str(pk_lock.get("title") or "")[:80],
            年份=pk_lock.get("year"),
            外部ID=str(cand_pack.get("lock_external_id") or ""),
            Provider=str(cand_pack.get("lock_provider") or ""),
            锁定阶段=str(cand_pack.get("lock_stage") or ""),
        )
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：外部 ID 锁定日志输出失败（已抑制，不中断流程）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )

    biz.step(
        "外部 ID 锁定：无需评分决策，直接绑定",
        i=6,
        total=7,
        evidence_level=_safe_int_or_none(state.evidence_level) or 0,
        evidence_level_desc=str(state.evidence_level_desc),
    )
    return locked_branch_payload(state, pk_lock, locked_tid)


__all__ = [
    "external_lock_branch",
    "extract_locked_candidate",
    "extract_locked_tid",
    "lock_rejected_by_type",
    "locked_branch_payload",
]
