from __future__ import annotations

import asyncio
import time
from typing import Any

from .candidate_locking import (
    external_lock_branch as _external_lock_branch,
)
from .candidate_locking import (
    locked_branch_payload as _locked_branch_payload,
)
from .flow_types import (
    ResolveShareCommand,
    ResolveShareState,
    build_finalize_branch_payload,
    hint_pack_state_from_payload,
    share_evidence_state_from_payload,
    tmdb_candidate_pack_from_payload,
)


def _safe_optional_int(value: Any) -> int | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any, default: int = 0) -> int:
    parsed = _safe_optional_int(value)
    return default if parsed is None else parsed


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value in (None, "") or isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _candidate_list_or_fallback(value: Any, fallback: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return list(value)
    return list(fallback) if isinstance(fallback, list) else []


def _cache_hit_branch(
    command: ResolveShareCommand,
    state: ResolveShareState,
    *,
    resolve_from_caches_initial_func: Any,
    biz: Any,
    logger: Any,
) -> dict[str, Any] | None:
    hit0 = None
    if not (command.hint_text or command.hint_text_raw or (command.season_hint is not None)):
        hit0 = resolve_from_caches_initial_func(
            cached_strong=state.cached_strong,
            share_code=state.share_code,
            receive_code=state.receive_code,
            decision_trace=state.decision_trace,
        )
    if not hit0:
        return None
    try:
        biz.ok(
            "命中缓存映射：跳过 TMDB 检索",
            来源=str(hit0.get("from") or hit0.get("from_source") or "cache"),
            TMDBID=hit0.get("tmdb_id"),
            类型=hit0.get("media_type"),
            分享码=state.share_code_hash,
            文件指纹=str(hit0.get("file_sig") or ""),
        )
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 捕获到异常（已抑制，不中断流程）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )
    return build_finalize_branch_payload(
        kind="return",
        out=hit0,
        note="✅ 分享识别流程结束（缓存命中分支）",
    )


async def _collect_share_evidence(
    command: ResolveShareCommand,
    state: ResolveShareState,
    *,
    fetch_share_evidence_func: Any,
    biz: Any,
    logger: Any,
) -> None:
    biz.step(
        "从115拉取分享快照并提取媒体证据：拉取分享目录/文件列表以推断媒体信息。失败将退化为仅用标题线索。",
        i=3,
        total=7,
        分享码=state.share_code_hash,
        已有提取码=bool(state.receive_code),
    )
    state.evidence_temp_unavailable = False
    state.evidence_weak = False
    state.evidence_reason = None
    state.evidence_reason_code = None
    state.evidence_error = None
    try:
        if state.share_code:
            t_ev = time.perf_counter()
            evidence = await fetch_share_evidence_func(
                share_url=command.share_url,
                share_code=state.share_code,
                receive_code=state.receive_code or "",
                decision_trace=state.decision_trace,
            )
            state.timer.mark("share115_evidence", t_ev)
            if isinstance(evidence, dict):
                evidence_state = share_evidence_state_from_payload(evidence)
                if evidence_state.ok and evidence_state.best:
                    state.best = dict(evidence_state.best)
                    state.file_sig = evidence_state.file_sig or None
                    state.evidence_weak = bool(evidence_state.evidence_weak)
                else:
                    state.evidence_temp_unavailable = bool(evidence_state.temp_unavailable)
                    state.evidence_reason = evidence_state.reason or None
                    state.evidence_reason_code = evidence_state.reason_code or None
                    state.evidence_error = evidence_state.error if isinstance(evidence_state.error, dict) else None
    except Exception as exc:
        state.evidence_reason = "share evidence fetch failed"
        state.evidence_reason_code = "share115_fetch_failed"
        state.evidence_error = {"error": type(exc).__name__, "message": str(exc)[:240]}
        logger.warn_once(
            "TG 机器人：share evidence fetch 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            exc=exc,
        )

    try:
        if state.file_sig:
            biz.ok(
                "115 证据已收集（可用于防误伤）",
                文件指纹=state.file_sig,
                证据偏弱=bool(state.evidence_weak),
                暂不可用=bool(state.evidence_temp_unavailable),
                原因码=(state.evidence_reason_code or None),
            )
        elif state.evidence_temp_unavailable:
            biz.warn(
                "115 证据暂不可用：将降级为标题识别（更易误伤）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                证据偏弱=bool(state.evidence_weak),
                暂不可用=True,
                原因码=(state.evidence_reason_code or None),
            )
        else:
            biz.warn(
                "115 证据不足：将降级为标题识别（更易误伤）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                证据偏弱=bool(state.evidence_weak),
                暂不可用=False,
                原因码=(state.evidence_reason_code or None),
            )
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 捕获到异常（已抑制，不中断流程）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )


def _apply_hint_pack(
    command: ResolveShareCommand,
    state: ResolveShareState,
    *,
    build_hint_pack_func: Any,
    biz: Any,
    logger: Any,
) -> None:
    hp = build_hint_pack_func(
        share_url=command.share_url,
        hint_text=command.hint_text,
        hint_text_raw=command.hint_text_raw,
        season_hint=command.season_hint,
        best=state.best if state.best else None,
        evidence_temp_unavailable=state.evidence_temp_unavailable,
        evidence_weak=state.evidence_weak,
    )
    hp_payload = hp if isinstance(hp, dict) else {}
    hint_state = hint_pack_state_from_payload(hp_payload)
    state.hints_main = list(hint_state.hints_main)
    state.hints_msg = list(hint_state.hints_msg)
    state.hints_extra = list(hint_state.hints_extra)
    state.hints2 = list(hint_state.hints2)
    state.q_title = str(hint_state.q_title or "").strip()
    state.q_year = hint_state.q_year
    state.tvish = bool(hint_state.tvish)
    state.season_hint_eff = hint_state.season_hint_eff
    state.force_mt = hint_state.force_mt
    state.clean_title = str(hint_state.clean_title or "").strip()
    state.clean_year = hint_state.clean_year
    state.clean_conf = float(hint_state.clean_conf or 0.0)
    state.clean_media_hint = hint_state.clean_media_hint
    state.standard_rate = float(hint_state.standard_rate or 0.0)
    state.episode_set = list(hint_state.episode_set)
    state.episode_best_files = list(hint_state.episode_best_files)
    state.episode_dup_count = int(hint_state.episode_dup_count or 0)
    state.count_mismatch = bool(hint_state.count_mismatch)
    state.share_title = str(hint_state.share_title or "").strip()
    state.filename = str(hint_state.filename or "").strip()
    state.hint_name = str(hint_state.hint_name or "").strip()
    state.dir_path = list(hint_state.dir_path)
    state.video_samples = list(hint_state.video_samples)
    state.video_count = int(hint_state.video_count or 0)
    state.vc_reliable = bool(hint_state.vc_reliable)
    state.evidence_temp_unavailable = bool(hint_state.evidence_temp_unavailable)
    state.evidence_weak = bool(hint_state.evidence_weak)
    state.evidence_level = int(hint_state.evidence_level or 0)
    state.evidence_level_desc = str(hint_state.evidence_level_desc or "")
    biz.step(
        "构造搜索提示：提取标题/年份/季信息用于 TMDB 检索",
        i=4,
        total=7,
        清洗标题=state.clean_title or None,
        清洗年份=state.clean_year,
        清洗置信度=round(float(state.clean_conf), 3),
        清洗类型=state.clean_media_hint,
        标题=state.q_title,
        年份=state.q_year,
        像剧集=bool(state.tvish),
        季=state.season_hint_eff,
        季推断=hp_payload.get("season_infer"),
        季置信度=hp_payload.get("season_level"),
        季来源=hp_payload.get("season_source"),
        用户指定季=command.season_hint,
        强制类型=state.force_mt,
        分享标题=state.share_title,
        文件名=state.filename or state.hint_name,
        提示数=(len(state.hints_main) + len(state.hints_msg) + len(state.hints_extra) + len(state.hints2)),
        视频数=state.video_count,
        视频数可信=bool(state.vc_reliable),
        标准化率=float(state.standard_rate),
        剧集数=len(state.episode_set or []),
        重复版本=int(state.episode_dup_count),
        数量不一致=bool(state.count_mismatch),
    )


async def _guard_cache_conflict(
    command: ResolveShareCommand,
    state: ResolveShareState,
    *,
    upsert_mapping_func: Any,
    biz: Any,
    logger: Any,
) -> None:
    try:
        import difflib
        import re

        def _norm(value: str) -> str:
            normalized = (value or "").strip().lower()
            return re.sub(r"[\s\-_.·:：/\\]+", "", normalized)

        cached = state.cached_strong if isinstance(state.cached_strong, dict) else None
        cached_tid = _safe_optional_int(cached.get("tmdb_id") if cached else None)
        if cached and cached.get("tmdb_id") and cached_tid is None:
            state.cached_strong = None
            return
        if not cached or cached_tid is None or cached_tid <= 0:
            return

        cached_mt = str(cached.get("media_type") or "").strip().lower()
        forced = str(state.force_mt or "").strip().lower()
        hint_title = str(state.q_title or command.hint_text_raw or "").strip()
        cached_title = str(cached.get("title") or cached.get("cached_title") or "").strip()
        type_conflict = bool(forced in {"tv", "movie"} and cached_mt in {"tv", "movie"} and cached_mt != forced)

        title_conflict = False
        a = _norm(hint_title)
        b = _norm(cached_title)
        if a and b and (a not in b) and (b not in a):
            title_conflict = difflib.SequenceMatcher(a=a, b=b).ratio() < 0.45

        if not (type_conflict or title_conflict):
            return

        biz.warn(
            "⚠️ 缓存绑定与本次线索冲突：将忽略旧绑定并重新识别。建议：如确认原绑定错误，可在完成后重新绑定覆盖。",
            分享码=state.share_code_hash,
            缓存TMDBID=cached_tid,
            缓存类型=cached_mt or None,
            强制类型=forced or None,
            线索标题=(hint_title[:80] if hint_title else None),
            缓存标题=(cached_title[:80] if cached_title else None),
            冲突类型=("type" if type_conflict else None),
            冲突标题=("title" if title_conflict else None),
        )
        try:
            confidence = float(cached.get("confidence") or 0.0)
        except Exception:
            confidence = 0.0
        try:
            await asyncio.to_thread(
                upsert_mapping_func,
                share_code=state.share_code,
                receive_code=(state.receive_code or cached.get("receive_code") or ""),
                tmdb_id=cached_tid,
                media_type=(cached_mt or "movie"),
                title=str(cached.get("title") or ""),
                year=cached.get("year"),
                season=cached.get("season"),
                strength="weak",
                confidence=min(confidence, 0.2),
                evidence_title=str(state.q_title or state.share_title or hint_title or ""),
                evidence_year=_safe_optional_int(state.q_year),
                file_sig=(str(cached.get("file_sig") or "") or None),
            )
        except Exception:
            logger.warn_once(
                "⚠️ 缓存降级写入失败：已忽略（不影响本次重新识别）。建议：检查存储连通性/写入权限。",
                key="suppressed:share_resolver:cache_downgrade",
                exc_info=True,
            )
        state.cached_weak = state.cached_strong
        state.cached_strong = None
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：缓存冲突检测失败（已忽略）。建议：如频繁出现请检查标题清洗/缓存结构。",
            key="suppressed:share_resolver:cache_conflict_guard",
            exc_info=True,
        )


def _missing_hints_branch(state: ResolveShareState) -> dict[str, Any] | None:
    if state.hints2:
        return None
    if not state.share_code:
        return build_finalize_branch_payload(
            kind="return",
            out={"ok": False, "reason": "share_code_missing", "decision_trace": state.decision_trace},
        )
    if state.evidence_temp_unavailable:
        return build_finalize_branch_payload(
            kind="return",
            out={
                "ok": False,
                "reason": (state.evidence_reason_code or "share115_temp_unavailable"),
                "share_code": state.share_code,
                "evidence_error": state.evidence_error,
                "decision_trace": state.decision_trace,
            },
            note="ℹ️ 分享识别流程结束：115 证据暂不可用（已降级/需重试）",
        )
    if state.evidence_reason_code and state.evidence_reason_code.startswith("share115_"):
        return build_finalize_branch_payload(
            kind="return",
            out={
                "ok": False,
                "reason": state.evidence_reason_code,
                "share_code": state.share_code,
                "evidence_error": state.evidence_error,
                "decision_trace": state.decision_trace,
            },
            note="ℹ️ 分享识别流程结束：115 证据失败（需处理/重试）",
        )
    if state.evidence_weak:
        return build_finalize_branch_payload(
            kind="return",
            out={
                "ok": False,
                "reason": "share_evidence_incomplete",
                "share_code": state.share_code,
                "decision_trace": state.decision_trace,
            },
            note="ℹ️ 分享识别流程结束：证据不足（需要更多片名线索）",
        )
    if state.evidence_reason:
        return build_finalize_branch_payload(
            kind="return",
            out={
                "ok": False,
                "reason": "share115_read_failed",
                "share_code": state.share_code,
                "evidence_error": state.evidence_error,
                "decision_trace": state.decision_trace,
            },
            note="ℹ️ 分享识别流程结束：115 读取失败（需重试/检查 cookie）",
        )
    return build_finalize_branch_payload(
        kind="return",
        out={"ok": False, "reason": "no_hints", "share_code": state.share_code, "decision_trace": state.decision_trace},
        note="ℹ️ 分享识别流程结束：无可用线索（无法匹配）",
    )


def _pre_resolve_branch(pre_resolve_result: dict[str, Any], state: ResolveShareState, *, biz: Any, logger: Any) -> dict[str, Any] | None:
    picked = pre_resolve_result.get("picked")
    if not picked:
        return None
    picked0 = dict(picked or {})
    try:
        biz.ok(
            "预检索命中：直接复用结果",
            来源=str(pre_resolve_result.get("from_source") or "auto"),
            TMDBID=picked0.get("tmdb_id"),
            类型=picked0.get("media_type"),
            标题=(picked0.get("title") or picked0.get("name")),
        )
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 捕获到异常（已抑制，不中断流程）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )
    return build_finalize_branch_payload(
        kind="persist",
        from_source=str(pre_resolve_result.get("from_source") or "auto"),
        used_title=str(pre_resolve_result.get("used_title") or state.q_title or ""),
        used_year=(int(pre_resolve_result.get("used_year")) if isinstance(pre_resolve_result.get("used_year"), int) else None),
        used_mt=str(pre_resolve_result.get("used_mt") or state.force_mt or ""),
        used_season=(int(pre_resolve_result.get("used_season")) if pre_resolve_result.get("used_season") is not None else None),
        cands_all=[picked0],
        cands_show=[picked0],
        picked=picked0,
        ok_pick=True,
        auto_strength="strong",
        decision="",
        decision_code="",
        note="✅ 分享识别流程结束（预检索命中分支）",
        finish_tmdb_id=picked0.get("tmdb_id"),
        finish_media_type=picked0.get("media_type"),
    )


def _filter_tv_candidates(state: ResolveShareState, *, logger: Any) -> None:
    if state.used_mt != "tv":
        return
    try:
        tv_show = [cand for cand in state.cands_show if str(cand.get("media_type") or "") == "tv"]
        if tv_show:
            state.cands_show = tv_show
        tv_all = [cand for cand in state.cands_all if str(cand.get("media_type") or "") == "tv"]
        if tv_all:
            state.cands_all = tv_all
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 捕获到异常（已抑制，不中断流程）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )


def _log_candidate_pack(state: ResolveShareState, cand_pack: dict[str, Any], *, biz: Any, logger: Any) -> None:
    try:
        biz.ok(
            "候选生成完成",
            候选总数=len(state.cands_all),
            展示数=len(state.cands_show),
            使用标题=state.used_title,
            使用年份=state.used_year,
            使用类型=state.used_mt,
            使用季=state.used_season,
            选中提示数=len(state.selected_hints),
            跳过StageB原因=str(cand_pack.get("skip_stage_b_reason") or ""),
        )
        top_show = list(state.cands_show[: min(8, len(state.cands_show))])
        for idx, cand in enumerate(top_show, start=1):
            try:
                biz.ok_item(
                    "候选",
                    i=idx,
                    total=len(top_show),
                    tmdb_id=cand.get("tmdb_id"),
                    media_type=cand.get("media_type"),
                    score=cand.get("_fused_score") if cand.get("_fused_score") is not None else cand.get("score"),
                    coverage=cand.get("coverage"),
                    cand_title=(
                        str(cand.get("title") or cand.get("name") or "")[:60] + ("…" if len(str(cand.get("title") or cand.get("name") or "")) > 60 else "")
                    ),
                )
            except Exception:
                logger.warn_once(
                    "⚠️ 非关键异常已忽略：⚠️ 捕获到异常（已抑制，不中断流程）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    exc_info=True,
                )
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 捕获到异常（已抑制，不中断流程）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )


def _log_decision_result(decision: dict[str, Any], state: ResolveShareState, *, biz: Any, logger: Any) -> None:
    try:
        decision_name = str(decision.get("decision") or "")
        decision_code = str(decision.get("decision_code") or "")
        strength_eff = str(decision.get("auto_strength") or "weak")
        if bool(decision.get("ok_pick")) and isinstance(decision.get("picked"), dict):
            picked = decision.get("picked") or {}
            if decision_name == "auto_bind" and strength_eff in {"strong", "medium"}:
                biz.ok(
                    "自动绑定",
                    tmdb_id=picked.get("tmdb_id"),
                    media_type=picked.get("media_type"),
                    picked_title=picked.get("title"),
                    year=picked.get("year"),
                    score=picked.get("score"),
                    coverage=picked.get("coverage"),
                    strength=strength_eff,
                    decision_code=(decision_code or None),
                )
            elif decision_name == "auto_subscribe_weak_single" and strength_eff == "weak":
                biz.info(
                    "仅1候选，已自动订阅（弱，可纠错）",
                    tmdb_id=picked.get("tmdb_id"),
                    media_type=picked.get("media_type"),
                    picked_title=picked.get("title"),
                    year=picked.get("year"),
                    score=picked.get("score"),
                    coverage=picked.get("coverage"),
                    strength=strength_eff,
                    decision_code=(decision_code or None),
                )
            else:
                biz.info(
                    "弱匹配（需确认）",
                    tmdb_id=picked.get("tmdb_id"),
                    media_type=picked.get("media_type"),
                    picked_title=picked.get("title"),
                    year=picked.get("year"),
                    score=picked.get("score"),
                    coverage=picked.get("coverage"),
                    strength=strength_eff,
                    decision_code=(decision_code or None),
                )
            return
        top0 = (state.cands_show[0] if state.cands_show else (state.cands_all[0] if state.cands_all else {})) or {}
        biz.warn(
            "需要人工选择：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            top_tmdb_id=top0.get("tmdb_id"),
            top_title=top0.get("title") or top0.get("name"),
            top_score=top0.get("_fused_score") if top0.get("_fused_score") is not None else top0.get("score"),
            top_coverage=top0.get("coverage"),
            strength=strength_eff,
            evidence_level=_safe_int(state.evidence_level),
            evidence_level_desc=str(state.evidence_level_desc),
            decision_code=(decision_code or None),
        )
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 捕获到异常（已抑制，不中断流程）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )


async def _prepare_candidate_context(
    command: ResolveShareCommand,
    state: ResolveShareState,
    *,
    resolve_from_caches_with_sig_func: Any,
    fetch_share_evidence_func: Any,
    build_hint_pack_func: Any,
    upsert_mapping_func: Any,
    biz: Any,
    logger: Any,
) -> dict[str, Any] | None:
    await _collect_share_evidence(
        command,
        state,
        fetch_share_evidence_func=fetch_share_evidence_func,
        biz=biz,
        logger=logger,
    )
    _apply_hint_pack(
        command,
        state,
        build_hint_pack_func=build_hint_pack_func,
        biz=biz,
        logger=logger,
    )
    await _guard_cache_conflict(
        command,
        state,
        upsert_mapping_func=upsert_mapping_func,
        biz=biz,
        logger=logger,
    )
    hit_sig, state.cached_strong, state.cached_weak, state.sig_mismatch = await resolve_from_caches_with_sig_func(
        cached_strong=state.cached_strong,
        cached_weak=state.cached_weak,
        share_code=state.share_code,
        receive_code=state.receive_code,
        file_sig=state.file_sig,
        best=state.best,
        share_title=state.share_title,
        filename=state.filename,
        hint_name=state.hint_name,
        decision_trace=state.decision_trace,
    )
    if hit_sig:
        return build_finalize_branch_payload(
            kind="return",
            out=hit_sig,
            note="✅ 分享识别流程结束（缓存签名命中分支）",
        )
    return _missing_hints_branch(state)


async def _build_candidate_pack(
    state: ResolveShareState,
    pre0: dict[str, Any],
    *,
    build_candidate_sets_func: Any,
    biz: Any,
) -> dict[str, Any]:
    biz.step(
        "在 TMDB 检索候选并合并结果",
        i=5,
        total=7,
        强制类型=state.force_mt,
        主提示数=len(state.hints_main),
        消息提示数=len(state.hints_msg),
        额外提示数=len(state.hints_extra),
        补充提示数=len(state.hints2),
    )
    t_cand = time.perf_counter()
    cand_pack = await build_candidate_sets_func(
        hints_main=state.hints_main,
        hints_msg=state.hints_msg,
        hints_extra=state.hints_extra,
        hints2=state.hints2,
        q_title=str(state.q_title or ""),
        q_year=_safe_optional_int(state.q_year),
        force_mt=state.force_mt,
        season_hint_eff=state.season_hint_eff,
        episode_set=state.episode_set,
        cached_fp_tid=state.cached_fp_tid,
        seed_candidates=pre0.get("seed_candidates"),
    )
    state.timer.mark("tmdb_candidates", t_cand)
    cand_state = tmdb_candidate_pack_from_payload(cand_pack if isinstance(cand_pack, dict) else {})
    state.cands_all = list(cand_state.cands_all)
    state.cands_show = list(cand_state.cands_show)
    state.used_season = cand_state.used_season
    state.used_title = cand_state.used_title
    state.used_year = cand_state.used_year
    state.used_mt = cand_state.used_mt
    return {
        "cands_all": list(cand_state.cands_all),
        "cands_show": list(cand_state.cands_show),
        "used_season": cand_state.used_season,
        "used_title": cand_state.used_title,
        "used_year": cand_state.used_year,
        "used_mt": cand_state.used_mt,
        "selected_hints": list(cand_state.selected_hints),
        "hint_src": dict(cand_state.hint_src),
        "has_main_hint": cand_state.has_main_hint,
        "skip_stage_b_reason": cand_state.skip_stage_b_reason,
        "locked": cand_state.locked,
        "locked_tmdb_id": cand_state.locked_tmdb_id,
        "lock_reason": cand_state.lock_reason,
        "lock_external_id": cand_state.lock_external_id,
        "lock_provider": cand_state.lock_provider,
        "lock_stage": cand_state.lock_stage,
    }


async def _run_decision_stage(
    state: ResolveShareState,
    *,
    decide_best_candidate_func: Any,
    biz: Any,
    logger: Any,
) -> dict[str, Any]:
    biz.step(
        "根据证据等级与候选评分做决策",
        i=6,
        total=7,
        证据等级=_safe_int(state.evidence_level),
        证据说明=str(state.evidence_level_desc),
        选中提示数=len(state.selected_hints),
        有主提示=bool(state.has_main_hint),
    )
    t_dec = time.perf_counter()
    decision = await decide_best_candidate_func(
        cands_all=state.cands_all,
        q_title=str(state.q_title or ""),
        q_year=_safe_optional_int(state.q_year),
        used_title=str(state.used_title or ""),
        used_year=_safe_optional_int(state.used_year),
        used_mt=str(state.used_mt or ""),
        used_season=_safe_optional_int(state.used_season),
        force_mt=state.force_mt,
        has_main_hint=state.has_main_hint,
        selected_hints_count=len(state.selected_hints),
        cands_show_count=len(state.cands_show),
        evidence_level=_safe_int(state.evidence_level),
        evidence_level_desc=str(state.evidence_level_desc),
        standard_rate=_safe_float(state.standard_rate),
        episode_set=state.episode_set,
        episode_best_files=state.episode_best_files,
        episode_dup_count=_safe_int(state.episode_dup_count),
        count_mismatch=bool(state.count_mismatch),
    )
    state.timer.mark("decide", t_dec)
    _log_decision_result(decision, state, biz=biz, logger=logger)
    return decision


async def resolve_candidate_flow(
    command: ResolveShareCommand,
    state: ResolveShareState,
    *,
    resolve_from_caches_initial_func: Any,
    resolve_from_caches_with_sig_func: Any,
    fetch_share_evidence_func: Any,
    build_hint_pack_func: Any,
    pre_resolve_func: Any,
    build_candidate_sets_func: Any,
    decide_best_candidate_func: Any,
    upsert_mapping_func: Any,
    biz: Any,
    logger: Any,
) -> dict[str, Any]:
    cache_branch = _cache_hit_branch(
        command,
        state,
        resolve_from_caches_initial_func=resolve_from_caches_initial_func,
        biz=biz,
        logger=logger,
    )
    if cache_branch:
        return cache_branch

    pre_branch = await _prepare_candidate_context(
        command,
        state,
        resolve_from_caches_with_sig_func=resolve_from_caches_with_sig_func,
        fetch_share_evidence_func=fetch_share_evidence_func,
        build_hint_pack_func=build_hint_pack_func,
        upsert_mapping_func=upsert_mapping_func,
        biz=biz,
        logger=logger,
    )
    if pre_branch:
        return pre_branch

    t_pre = time.perf_counter()
    pre0 = await pre_resolve_func(
        q_title=str(state.q_title or ""),
        q_year=_safe_optional_int(state.q_year),
        season_hint_eff=_safe_optional_int(state.season_hint_eff),
        tvish=bool(state.tvish),
        vc_reliable=bool(state.vc_reliable),
        video_count=_safe_int(state.video_count),
        hints2=state.hints2,
        filename=state.filename,
        hint_name=state.hint_name,
        share_title=state.share_title,
        dir_path=state.dir_path,
        force_mt=state.force_mt,
        cached_weak=state.cached_weak,
        decision_trace=state.decision_trace,
    )
    state.timer.mark("pre_resolve", t_pre)
    state.cached_fp_tid = pre0.get("cached_fp_tid")

    pre_branch = _pre_resolve_branch(pre0, state, biz=biz, logger=logger)
    if pre_branch:
        return pre_branch

    cand_pack = await _build_candidate_pack(
        state,
        pre0,
        build_candidate_sets_func=build_candidate_sets_func,
        biz=biz,
    )

    lock_branch = _external_lock_branch(state, cand_pack, biz=biz, logger=logger)
    if lock_branch:
        return lock_branch

    _filter_tv_candidates(state, logger=logger)
    state.selected_hints = list(cand_pack.get("selected_hints") or [])
    state.has_main_hint = bool(cand_pack.get("has_main_hint"))
    _log_candidate_pack(state, cand_pack, biz=biz, logger=logger)

    dec = await _run_decision_stage(
        state,
        decide_best_candidate_func=decide_best_candidate_func,
        biz=biz,
        logger=logger,
    )

    picked = dec.get("picked") if isinstance(dec.get("picked"), dict) else None
    return build_finalize_branch_payload(
        kind="persist",
        from_source="auto",
        used_title=str(state.used_title or ""),
        used_year=_safe_optional_int(state.used_year),
        used_mt=str(state.used_mt or ""),
        used_season=_safe_optional_int(state.used_season),
        cands_all=_candidate_list_or_fallback(dec.get("cands_all"), state.cands_all),
        cands_show=list(state.cands_show),
        picked=picked,
        ok_pick=bool(dec.get("ok_pick")),
        auto_strength=dec.get("auto_strength"),
        decision=str(dec.get("decision") or ""),
        decision_code=str(dec.get("decision_code") or ""),
        finish_tmdb_id=(picked.get("tmdb_id") if isinstance(picked, dict) else None),
        finish_media_type=((picked.get("media_type") if isinstance(picked, dict) else None) or str(state.used_mt or "")),
    )


__all__ = ["resolve_candidate_flow", "_external_lock_branch", "_locked_branch_payload"]
