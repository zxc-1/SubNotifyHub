from __future__ import annotations

import asyncio
import time
from typing import Any

from core.suppress import safe_int

from .flow_types import FinalizeBranchState, ResolveShareCommand, ResolveShareState, finalize_branch_state_from_payload


def _optional_int(value: Any) -> int | None:
    return safe_int(value) if value is not None else None


def _int_value(value: Any, default: int = 0) -> int:
    return safe_int(value, default=default) or default


def _emit_finish(
    state: ResolveShareState,
    out: dict[str, Any],
    *,
    note: str,
    biz: Any,
    tmdb_id: Any = None,
    media_type: Any = None,
    decision: str = "",
    decision_code: str = "",
) -> None:
    try:
        okv = bool(out.get("ok"))
    except Exception:
        okv = False
    try:
        (biz.ok if okv else biz.info)(
            note,
            stage="share_resolve",
            share_code_hash=state.share_code_hash,
            tmdb_id=tmdb_id if tmdb_id is not None else out.get("tmdb_id"),
            media_type=media_type if media_type is not None else out.get("media_type"),
            trace_id=state.trace_id,
            elapsed_ms=state.timer.total_ms(),
            stage_ms=state.timer.stage_ms,
            top_slow_stages=state.timer.top_slow(),
            decision=decision or None,
            decision_code=decision_code or None,
        )
    except Exception:
        return


def _build_finalize_kwargs(
    command: ResolveShareCommand,
    state: ResolveShareState,
    branch_state: FinalizeBranchState,
) -> dict[str, Any]:
    return {
        "from_source": str(branch_state.from_source or "auto"),
        "chat_id": command.chat_id,
        "user_id": command.user_id,
        "share_url": command.share_url,
        "share_code": state.share_code,
        "receive_code": state.receive_code,
        "file_sig": state.file_sig,
        "share_title": state.share_title,
        "filename": state.filename,
        "hint_name": state.hint_name,
        "q_title": str(state.q_title or ""),
        "q_year": _optional_int(state.q_year),
        "used_title": str(branch_state.used_title or state.used_title or ""),
        "used_year": branch_state.used_year,
        "used_mt": str(branch_state.used_mt or state.used_mt or ""),
        "used_season": branch_state.used_season,
        "force_mt": state.force_mt,
        "evidence_temp_unavailable": bool(state.evidence_temp_unavailable),
        "evidence_weak": bool(state.evidence_weak),
        "evidence_level": _int_value(state.evidence_level),
        "evidence_level_desc": str(state.evidence_level_desc),
        "has_msg_hints": bool(state.hints_msg),
        "decision_trace": state.decision_trace,
        "cands_all": list(branch_state.cands_all),
        "cands_show": list(branch_state.cands_show),
        "picked": branch_state.picked,
        "ok_pick": bool(branch_state.ok_pick),
        "auto_strength": branch_state.auto_strength,
        "decision": str(branch_state.decision or ""),
        "decision_code": str(branch_state.decision_code or ""),
    }


async def finalize_share_resolution(
    command: ResolveShareCommand,
    state: ResolveShareState,
    *,
    branch_result: dict[str, Any],
    finalize_func: Any,
    upsert_mapping_func: Any,
    biz: Any,
) -> dict[str, Any]:
    branch_state = finalize_branch_state_from_payload(branch_result)
    kind = branch_state.kind

    if kind == "return":
        out = dict(branch_state.out)
        note = str(branch_state.note or ("✅ 分享识别流程结束" if out.get("ok") else "ℹ️ 分享识别流程结束"))
        _emit_finish(state, out, note=note, biz=biz)
        return out

    if kind == "explicit":
        if state.share_code:
            t_up = time.perf_counter()
            await asyncio.to_thread(
                upsert_mapping_func,
                share_code=state.share_code,
                receive_code=state.receive_code,
                tmdb_id=int(branch_state.tmdb_id or 0),
                media_type=str(branch_state.media_type),
                title="",
                year=None,
                season=int(command.season_hint) if command.season_hint is not None else None,
                strength="strong",
                confidence=1.0,
                evidence_title=(command.hint_text or "") if isinstance(command.hint_text, str) else "",
                evidence_year=None,
                file_sig=state.file_sig,
            )
            state.timer.mark("persist_mapping", t_up)
        biz.step("持久化识别结果并返回：写入映射/缓存并生成回复文本返回给用户。无需操作。", i=7, total=7, 已自动选择=True, 自动强度="strong")
        out = {
            "ok": True,
            "tmdb_id": int(branch_state.tmdb_id or 0),
            "share_code": state.share_code,
            "receive_code": state.receive_code,
            "file_sig": state.file_sig or "",
            "share_title": str(state.best.get("share_title") or "").strip() if isinstance(state.best, dict) else "",
            "from": str(branch_state.from_source or "explicit"),
            "media_type": str(branch_state.media_type),
            "decision_trace": state.decision_trace,
        }
        _emit_finish(
            state,
            out,
            note=str(branch_state.note or "✅ 分享识别流程结束（显式 TMDB 分支）"),
            biz=biz,
            tmdb_id=branch_state.finish_tmdb_id,
            media_type=branch_state.finish_media_type,
        )
        return out

    biz.step(
        "持久化识别结果并返回",
        i=7,
        total=7,
        已自动选择=bool(branch_state.ok_pick),
        自动强度=str(branch_state.auto_strength or ""),
        决策=str(branch_state.decision or ""),
    )
    t_fin = time.perf_counter()
    out = await finalize_func(**_build_finalize_kwargs(command, state, branch_state))
    state.timer.mark("finalize", t_fin)

    note = str(branch_state.note or ("✅ 分享识别流程结束" if out.get("ok") else "ℹ️ 分享识别流程结束（未自动绑定/需要继续操作）"))
    _emit_finish(
        state,
        out,
        note=note,
        biz=biz,
        tmdb_id=branch_state.finish_tmdb_id,
        media_type=branch_state.finish_media_type,
        decision=str(branch_state.decision or ""),
        decision_code=str(branch_state.decision_code or ""),
    )
    return out


__all__ = ["finalize_share_resolution"]
