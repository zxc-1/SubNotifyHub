"""Persistence stage for share->TMDB resolver (stage ⑥).

This module writes:
- share_code -> tmdb_id mapping (strong/weak)
- title fingerprint mapping (cross share reuse)
- optional global series fingerprints (tv only)
- pending choice tokens (need_pick / weak-pick correction)

It returns the final response dict used by upstream callers.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger_adapter
from core.suppress import safe_float, safe_int
from ports.settings_provider import get_settings

from .ports_access import tmdb
from .repo import create_pending_choice, upsert_mapping, upsert_series_mapping, upsert_title_mapping

logger = get_biz_logger_adapter(__name__)


def _coerce_evidence_level(evidence_level: int) -> int:
    try:
        return int(evidence_level or 0)
    except (ValueError, TypeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：证据等级读取失败（已忽略） - evidence_level={evidence_level}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return 2


def _normalize_auto_strength(auto_strength: Optional[str], ok_pick: bool) -> str:
    strength = str(auto_strength or ("strong" if ok_pick else "weak")).strip().lower() or "weak"
    return strength if strength in {"strong", "medium", "weak"} else "weak"


def _season_value(used_season: Any) -> Optional[int]:
    return safe_int(used_season) if used_season is not None else None


def _can_learn_global_mappings(evidence_weak: bool, ev_lv: int) -> bool:
    return (not evidence_weak) and ev_lv >= 2


def _evidence_title(q_title: str, used_title: str, picked: Optional[Dict[str, Any]]) -> str:
    return str((q_title or used_title or (picked or {}).get("title") or "").strip())


def _evidence_year(q_year: Optional[int], used_year: Optional[int], picked: Optional[Dict[str, Any]]) -> Optional[int]:
    return q_year or used_year or ((picked or {}).get("year") if isinstance(picked, dict) else None)


def _picked_media_type(picked: Dict[str, Any], used_mt: str) -> str:
    return str(picked.get("media_type") or used_mt or "movie").strip().lower() or "movie"


def _candidate_confidence(candidate: Dict[str, Any]) -> float:
    return safe_float((candidate or {}).get("score"), default=0.0) or 0.0


async def _persist_auto_mapping(
    *,
    share_code: str,
    receive_code: str,
    file_sig: Optional[str],
    q_title: str,
    q_year: Optional[int],
    used_title: str,
    used_year: Optional[int],
    used_season: Optional[int],
    picked: Dict[str, Any],
    auto_strength_eff: str,
) -> None:
    if not share_code:
        return
    await asyncio.to_thread(
        upsert_mapping,
        share_code=share_code,
        receive_code=receive_code,
        tmdb_id=int(picked.get("tmdb_id") or 0),
        media_type=str(picked.get("media_type") or "movie"),
        title=str(picked.get("title") or ""),
        year=safe_int(picked.get("year")) or (q_year or used_year),
        season=_season_value(used_season),
        strength=auto_strength_eff,
        confidence=_candidate_confidence(picked),
        evidence_title=q_title or used_title,
        evidence_year=q_year or used_year,
        file_sig=file_sig,
    )


async def _learn_title_mapping(
    *,
    tmdb_id: int,
    q_title: str,
    q_year: Optional[int],
    used_title: str,
    used_year: Optional[int],
    used_mt: str,
    used_season: Optional[int],
    picked: Dict[str, Any],
) -> None:
    ev_t = _evidence_title(q_title, used_title, picked)
    if not ev_t:
        return
    ev_y = _evidence_year(q_year, used_year, picked)
    ev_mt = _picked_media_type(picked, used_mt)
    ev_s = _season_value(used_season)
    matcher = tmdb()

    fp1 = matcher.make_title_fingerprint(ev_t, ev_y, ev_mt, ev_s)
    await asyncio.to_thread(
        upsert_title_mapping,
        fp=fp1,
        tmdb_id=tmdb_id,
        media_type=ev_mt,
        title=str(picked.get("title") or ""),
        year=ev_y,
        season=ev_s,
        confidence=_candidate_confidence(picked),
        source="auto",
    )
    if ev_s is None:
        return
    fp2 = matcher.make_title_fingerprint(ev_t, ev_y, ev_mt, None)
    await asyncio.to_thread(
        upsert_title_mapping,
        fp=fp2,
        tmdb_id=tmdb_id,
        media_type=ev_mt,
        title=str(picked.get("title") or ""),
        year=ev_y,
        season=None,
        confidence=_candidate_confidence(picked),
        source="auto",
    )


def _preferred_series_year(det_zh: Any, det_en: Any, ev_y2: Optional[int]) -> Optional[int]:
    for det in (det_zh, det_en):
        if not (isinstance(det, dict) and det.get("year") is not None):
            continue
        try:
            return int(det.get("year"))
        except (ValueError, TypeError) as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：TMDB 年份读取失败（已忽略） - year={det.get('year')}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
    if ev_y2 is None:
        return None
    try:
        return int(ev_y2)
    except (ValueError, TypeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：证据年份读取失败（已忽略） - ev_y2={ev_y2}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None


def _series_titles_for_keys(ev_t2: str, picked: Dict[str, Any], det_zh: Any, det_en: Any) -> List[str]:
    titles_for_keys: List[str] = []
    for title in (ev_t2, str(picked.get("title") or "").strip()):
        if title:
            titles_for_keys.append(title)
    for det in (det_zh, det_en):
        if not isinstance(det, dict):
            continue
        for key in ("title", "original_title"):
            value = str(det.get(key) or "").strip()
            if value:
                titles_for_keys.append(value)
    return list(dict.fromkeys(titles_for_keys))


async def _learn_series_mapping(
    *,
    tmdb_id: int,
    q_title: str,
    q_year: Optional[int],
    used_title: str,
    used_year: Optional[int],
    used_mt: str,
    picked: Dict[str, Any],
) -> None:
    ev_t2 = _evidence_title(q_title, used_title, picked)
    ev_y2 = _evidence_year(q_year, used_year, picked)
    ev_mt2 = _picked_media_type(picked, used_mt)
    if ev_mt2 != "tv":
        return

    matcher = tmdb()
    det_zh = await matcher.fetch_tmdb_detail(int(tmdb_id), prefer_media_type="tv")
    det_en = await matcher.fetch_tmdb_detail(int(tmdb_id), prefer_media_type="tv", language="en-US", region="US")
    year_pref = _preferred_series_year(det_zh, det_en, ev_y2)
    uniq_titles = _series_titles_for_keys(ev_t2, picked, det_zh, det_en)

    for title in uniq_titles:
        for series_key in matcher.make_series_fingerprints(title, year_pref):
            await asyncio.to_thread(
                upsert_series_mapping,
                sk=series_key,
                tmdb_id=tmdb_id,
                media_type="tv",
                title=str(picked.get("title") or ""),
                year=safe_int(picked.get("year")) or year_pref,
                confidence=_candidate_confidence(picked),
                source="auto_strong",
            )


def _weak_pick_candidates(cands_all: List[Dict[str, Any]], cands_show: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    weak_candidates = cands_show
    corr_candidates = (cands_all[:8] if isinstance(cands_all, list) else weak_candidates) or weak_candidates
    return corr_candidates


def _build_pending_choice(
    *,
    chat_id: int,
    user_id: int,
    share_url: str,
    share_code: str,
    receive_code: str,
    used_season: Optional[int],
    q_title: str,
    used_title: str,
    q_year: Optional[int],
    used_year: Optional[int],
    used_mt: str,
    force_mt: Optional[str],
    file_sig: Optional[str],
    candidates: List[Dict[str, Any]],
) -> str:
    return create_pending_choice(
        chat_id=chat_id,
        user_id=user_id,
        share_url=share_url,
        share_code=share_code,
        receive_code=receive_code,
        season=_season_value(used_season),
        evidence_title=q_title or used_title,
        evidence_year=q_year or used_year,
        evidence_media_type=str(used_mt or force_mt or ""),
        file_sig=file_sig,
        candidates=candidates,
    )


def _auto_response(
    *,
    from_source: str,
    share_code: str,
    receive_code: str,
    share_title: str,
    auto_strength_eff: str,
    decision: Optional[str],
    decision_code: Optional[str],
    weak_pick_token: Optional[str],
    weak_candidates: Optional[List[Dict[str, Any]]],
    picked: Dict[str, Any],
    filename: str,
    hint_name: str,
    used_season: Optional[int],
    used_mt: str,
    decision_trace: List[str],
) -> Dict[str, Any]:
    return {
        "ok": True,
        "tmdb_id": int(picked.get("tmdb_id") or 0),
        "share_code": share_code,
        "receive_code": receive_code,
        "share_title": share_title,
        "from": str(from_source or "auto"),
        "auto_strength": auto_strength_eff,
        "decision": str(decision or ""),
        "decision_code": str(decision_code or ""),
        "weak_pick_token": weak_pick_token,
        "weak_candidates": weak_candidates,
        "picked": picked,
        "filename": filename,
        "hint_name": hint_name,
        "season": used_season,
        "media_type": picked.get("media_type") or used_mt,
        "decision_trace": decision_trace,
    }


def _build_no_candidates_response(
    *,
    evidence_temp_unavailable: bool,
    evidence_weak: bool,
    has_msg_hints: bool,
    share_code: str,
    share_title: str,
    filename: str,
    hint_name: str,
    used_title: str,
    used_year: Optional[int],
    used_mt: str,
    used_season: Optional[int],
    decision_trace: List[str],
) -> Dict[str, Any]:
    settings = get_settings()
    if not str(getattr(settings, "TMDB_API_KEY", "") or "").strip():
        return {
            "ok": False,
            "reason": "no_tmdb_api_key",
            "share_code": share_code,
            "decision_trace": decision_trace,
        }
    reason = (
        "share115_temp_unavailable"
        if (evidence_temp_unavailable and not has_msg_hints)
        else ("share_evidence_incomplete" if (evidence_weak and not has_msg_hints) else "no_candidates")
    )
    return {
        "ok": False,
        "reason": reason,
        "share_code": share_code,
        "share_title": share_title,
        "filename": filename,
        "hint_name": hint_name,
        "title": used_title,
        "year": used_year,
        "media_type": used_mt,
        "season": used_season,
        "decision_trace": decision_trace,
    }


async def _persist_weak_hint(
    *,
    share_code: str,
    receive_code: str,
    file_sig: Optional[str],
    q_title: str,
    used_title: str,
    q_year: Optional[int],
    used_year: Optional[int],
    used_mt: str,
    used_season: Optional[int],
    cands_all: List[Dict[str, Any]],
    evidence_temp_unavailable: bool,
    ev_lv: int,
) -> None:
    if not share_code or not cands_all or ev_lv < 2 or evidence_temp_unavailable:
        return
    try:
        best = cands_all[0]
        best_score = float(best.get("score") or 0.0)
    except (ValueError, TypeError, IndexError, KeyError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：最佳候选读取失败（已忽略） - cands_all={len(cands_all) if cands_all else 0}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return
    if best_score < 0.75:
        return
    try:
        await asyncio.to_thread(
            upsert_mapping,
            share_code=share_code,
            receive_code=receive_code,
            tmdb_id=int(best.get("tmdb_id") or 0),
            media_type=str(best.get("media_type") or used_mt or "movie"),
            title=str(best.get("title") or ""),
            year=best.get("year"),
            season=_season_value(used_season),
            strength="weak",
            confidence=best_score,
            evidence_title=q_title or used_title,
            evidence_year=q_year or used_year,
            file_sig=file_sig,
        )
    except Exception as e:
        logger.warn_once("weak hint upsert 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)


def _manual_pick_response(
    *,
    token: str,
    cands_show: List[Dict[str, Any]],
    decision: Optional[str],
    decision_code: Optional[str],
    ev_lv: int,
    evidence_level_desc: Optional[str],
    share_code: str,
    receive_code: str,
    share_title: str,
    filename: str,
    used_title: str,
    used_year: Optional[int],
    used_mt: str,
    used_season: Optional[int],
    decision_trace: List[str],
) -> Dict[str, Any]:
    return {
        "ok": False,
        "reason": "need_pick",
        "token": token,
        "candidates": cands_show,
        "decision": str(decision or "need_manual_pick"),
        "decision_code": str(decision_code or ""),
        "evidence_level": int(ev_lv),
        "evidence_level_desc": str(evidence_level_desc or ""),
        "share_code": share_code,
        "receive_code": receive_code,
        "share_title": share_title,
        "filename": filename,
        "title": used_title,
        "year": used_year,
        "media_type": used_mt,
        "season": used_season,
        "decision_trace": decision_trace,
    }


async def _finalize_auto_path(ctx: Dict[str, Any]) -> Dict[str, Any]:
    picked = ctx["picked"]
    tmdb_id = int(picked["tmdb_id"])
    auto_strength_eff = _normalize_auto_strength(ctx["auto_strength"], ctx["ok_pick"])

    await _persist_auto_mapping(
        share_code=ctx["share_code"],
        receive_code=ctx["receive_code"],
        file_sig=ctx["file_sig"],
        q_title=ctx["q_title"],
        q_year=ctx["q_year"],
        used_title=ctx["used_title"],
        used_year=ctx["used_year"],
        used_season=ctx["used_season"],
        picked=picked,
        auto_strength_eff=auto_strength_eff,
    )

    if _can_learn_global_mappings(ctx["evidence_weak"], ctx["ev_lv"]):
        try:
            await _learn_title_mapping(
                tmdb_id=tmdb_id,
                q_title=ctx["q_title"],
                q_year=ctx["q_year"],
                used_title=ctx["used_title"],
                used_year=ctx["used_year"],
                used_mt=ctx["used_mt"],
                used_season=ctx["used_season"],
                picked=picked,
            )
        except Exception as e:
            logger.warn_once("title mapping upsert 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    try:
        if _can_learn_global_mappings(ctx["evidence_weak"], ctx["ev_lv"]) and auto_strength_eff == "strong":
            await _learn_series_mapping(
                tmdb_id=tmdb_id,
                q_title=ctx["q_title"],
                q_year=ctx["q_year"],
                used_title=ctx["used_title"],
                used_year=ctx["used_year"],
                used_mt=ctx["used_mt"],
                picked=picked,
            )
    except Exception as e:
        logger.warn_once("series mapping upsert 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    weak_pick_token = None
    weak_candidates = None
    try:
        if auto_strength_eff == "weak" and ctx["cands_all"]:
            weak_candidates = ctx["cands_show"]
            corr_candidates = _weak_pick_candidates(ctx["cands_all"], ctx["cands_show"])
            weak_pick_token = _build_pending_choice(
                chat_id=ctx["chat_id"],
                user_id=ctx["user_id"],
                share_url=ctx["share_url"],
                share_code=ctx["share_code"],
                receive_code=ctx["receive_code"],
                used_season=ctx["used_season"],
                q_title=ctx["q_title"],
                used_title=ctx["used_title"],
                q_year=ctx["q_year"],
                used_year=ctx["used_year"],
                used_mt=ctx["used_mt"],
                force_mt=ctx["force_mt"],
                file_sig=ctx["file_sig"],
                candidates=corr_candidates,
            )
    except Exception as e:
        logger.warn_once("weak-pick token creation 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    return _auto_response(
        from_source=ctx["from_source"],
        share_code=ctx["share_code"],
        receive_code=ctx["receive_code"],
        share_title=ctx["share_title"],
        auto_strength_eff=auto_strength_eff,
        decision=ctx["decision"],
        decision_code=ctx["decision_code"],
        weak_pick_token=weak_pick_token,
        weak_candidates=weak_candidates,
        picked=picked,
        filename=ctx["filename"],
        hint_name=ctx["hint_name"],
        used_season=ctx["used_season"],
        used_mt=ctx["used_mt"],
        decision_trace=ctx["decision_trace"],
    )


async def _finalize_manual_path(ctx: Dict[str, Any]) -> Dict[str, Any]:
    if not ctx["cands_all"]:
        return _build_no_candidates_response(
            evidence_temp_unavailable=ctx["evidence_temp_unavailable"],
            evidence_weak=ctx["evidence_weak"],
            has_msg_hints=ctx["has_msg_hints"],
            share_code=ctx["share_code"],
            share_title=ctx["share_title"],
            filename=ctx["filename"],
            hint_name=ctx["hint_name"],
            used_title=ctx["used_title"],
            used_year=ctx["used_year"],
            used_mt=ctx["used_mt"],
            used_season=ctx["used_season"],
            decision_trace=ctx["decision_trace"],
        )

    await _persist_weak_hint(
        share_code=ctx["share_code"],
        receive_code=ctx["receive_code"],
        file_sig=ctx["file_sig"],
        q_title=ctx["q_title"],
        used_title=ctx["used_title"],
        q_year=ctx["q_year"],
        used_year=ctx["used_year"],
        used_mt=ctx["used_mt"],
        used_season=ctx["used_season"],
        cands_all=ctx["cands_all"],
        evidence_temp_unavailable=ctx["evidence_temp_unavailable"],
        ev_lv=ctx["ev_lv"],
    )

    token = _build_pending_choice(
        chat_id=ctx["chat_id"],
        user_id=ctx["user_id"],
        share_url=ctx["share_url"],
        share_code=ctx["share_code"],
        receive_code=ctx["receive_code"],
        used_season=ctx["used_season"],
        q_title=ctx["q_title"],
        used_title=ctx["used_title"],
        q_year=ctx["q_year"],
        used_year=ctx["used_year"],
        used_mt=ctx["used_mt"],
        force_mt=ctx["force_mt"],
        file_sig=ctx["file_sig"],
        candidates=ctx["cands_show"],
    )
    return _manual_pick_response(
        token=token,
        cands_show=ctx["cands_show"],
        decision=ctx["decision"],
        decision_code=ctx["decision_code"],
        ev_lv=ctx["ev_lv"],
        evidence_level_desc=ctx["evidence_level_desc"],
        share_code=ctx["share_code"],
        receive_code=ctx["receive_code"],
        share_title=ctx["share_title"],
        filename=ctx["filename"],
        used_title=ctx["used_title"],
        used_year=ctx["used_year"],
        used_mt=ctx["used_mt"],
        used_season=ctx["used_season"],
        decision_trace=ctx["decision_trace"],
    )


async def _finalize_impl(
    *,
    from_source: str = "auto",
    chat_id: int,
    user_id: int,
    share_url: str,
    share_code: str,
    receive_code: str,
    file_sig: Optional[str],
    share_title: str,
    filename: str,
    hint_name: str,
    q_title: str,
    q_year: Optional[int],
    used_title: str,
    used_year: Optional[int],
    used_mt: str,
    used_season: Optional[int],
    force_mt: Optional[str],
    evidence_temp_unavailable: bool,
    evidence_weak: bool,
    evidence_level: int = 2,
    evidence_level_desc: Optional[str] = None,
    has_msg_hints: bool,
    decision_trace: List[str],
    cands_all: List[Dict[str, Any]],
    cands_show: List[Dict[str, Any]],
    picked: Optional[Dict[str, Any]],
    ok_pick: bool,
    auto_strength: Optional[str],
    decision: Optional[str] = None,
    decision_code: Optional[str] = None,
) -> Dict[str, Any]:
    """Persist final decision and build response."""
    ev_lv = _coerce_evidence_level(evidence_level)
    if ev_lv <= 1 and str(decision_code or "") != "AUTO_BIND_STRONG_EQ":
        picked = None
        ok_pick = False
        auto_strength = "weak"
        if isinstance(decision_trace, list):
            decision_trace.append(f"gate:{evidence_level_desc or 'L1'}")

    # learning gate stays here conceptually: (not evidence_weak) and ev_lv >= 2
    ctx = dict(locals())
    if picked and picked.get("tmdb_id"):
        return await _finalize_auto_path(ctx)
    return await _finalize_manual_path(ctx)


async def finalize(
    *,
    from_source: str = "auto",
    chat_id: int,
    user_id: int,
    share_url: str,
    share_code: str,
    receive_code: str,
    file_sig: Optional[str],
    share_title: str,
    filename: str,
    hint_name: str,
    q_title: str,
    q_year: Optional[int],
    used_title: str,
    used_year: Optional[int],
    used_mt: str,
    used_season: Optional[int],
    force_mt: Optional[str],
    evidence_temp_unavailable: bool,
    evidence_weak: bool,
    evidence_level: int = 2,
    evidence_level_desc: Optional[str] = None,
    has_msg_hints: bool = False,
    decision_trace: List[str] | None = None,
    cands_all: List[Dict[str, Any]] | None = None,
    cands_show: List[Dict[str, Any]] | None = None,
    picked: Optional[Dict[str, Any]] = None,
    ok_pick: bool = False,
    auto_strength: Optional[str] = None,
    decision: Optional[str] = None,
    decision_code: Optional[str] = None,
) -> Dict[str, Any]:
    # Keep the learning gate explicit at the facade level for审计/测试：
    # only learn when `not evidence_weak` and evidence_level >= 2.
    _can_learn = (not evidence_weak) and _coerce_evidence_level(evidence_level) >= 2
    del _can_learn
    return await _finalize_impl(
        from_source=from_source,
        chat_id=chat_id,
        user_id=user_id,
        share_url=share_url,
        share_code=share_code,
        receive_code=receive_code,
        file_sig=file_sig,
        share_title=share_title,
        filename=filename,
        hint_name=hint_name,
        q_title=q_title,
        q_year=q_year,
        used_title=used_title,
        used_year=used_year,
        used_mt=used_mt,
        used_season=used_season,
        force_mt=force_mt,
        evidence_temp_unavailable=evidence_temp_unavailable,
        evidence_weak=evidence_weak,
        evidence_level=evidence_level,
        evidence_level_desc=evidence_level_desc,
        has_msg_hints=has_msg_hints,
        decision_trace=list(decision_trace or []),
        cands_all=list(cands_all or []),
        cands_show=list(cands_show or []),
        picked=picked,
        ok_pick=ok_pick,
        auto_strength=auto_strength,
        decision=decision,
        decision_code=decision_code,
    )
