from __future__ import annotations

import asyncio
import time
from typing import Any

from core.suppress import safe_hash8, safe_int

from .flow_types import ResolveShareCommand, ResolveShareState, build_finalize_branch_payload


def _log_prepare_start(command: ResolveShareCommand, state: ResolveShareState, *, biz: Any) -> None:
    biz.step(
        "开始解析分享链接并准备识别：准备解析 URL、提取线索并决定识别路径。无需操作。",
        i=1,
        total=7,
        显式TMDBID=bool(command.explicit_tmdb_id),
    )
    state.decision_trace.append("start")


def _warm_tmdb_factory(command: ResolveShareCommand, *, tmdb_factory: Any, logger: Any) -> None:
    try:
        tmdb_factory()
    except Exception as exc:
        logger.warn_once(
            "TMDB 预热失败：已忽略并继续后续识别流程。",
            extra={"chat_id": command.chat_id, "user_id": command.user_id},
            exc=exc,
        )


async def _cleanup_pending(command: ResolveShareCommand, state: ResolveShareState, *, cleanup_pending_func: Any, logger: Any) -> None:
    t_cleanup = time.perf_counter()
    try:
        await asyncio.to_thread(cleanup_pending_func, 1800)
    except Exception as exc:
        logger.warn_once(
            "TG 机器人：cleanup_pending 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            extra={"chat_id": command.chat_id, "user_id": command.user_id},
            exc=exc,
        )
    finally:
        state.timer.mark("cleanup_pending", t_cleanup)


def _empty_url_branch(state: ResolveShareState) -> dict[str, Any]:
    return build_finalize_branch_payload(
        kind="return",
        out={"ok": False, "reason": "empty_url", "decision_trace": state.decision_trace},
        note="ℹ️ 分享识别流程结束：输入为空（无法识别）",
    )


def _parse_share_url_into_state(command: ResolveShareCommand, state: ResolveShareState, share_client: Any) -> None:
    share_code, receive_code = share_client.parse_share_url(command.share_url)
    state.share_code = str(share_code or "").strip()
    state.receive_code = str(receive_code or "").strip()
    state.share_code_hash = safe_hash8(state.share_code)
    state.rc_from_url = bool(state.receive_code)


async def _load_cached_mapping(state: ResolveShareState, *, get_mapping_func: Any) -> None:
    if not state.share_code:
        return
    t_map = time.perf_counter()
    mapping = await asyncio.to_thread(get_mapping_func, state.share_code)
    state.timer.mark("mapping_lookup", t_map)
    mapping_tid = safe_int(mapping.get("tmdb_id")) if mapping else None
    if mapping and mapping_tid and mapping_tid > 0:
        strength = str(mapping.get("strength") or "strong").strip().lower()
        if strength in {"strong", "medium"}:
            state.cached_strong = mapping
        else:
            state.cached_weak = mapping


def _apply_cached_receive_code(state: ResolveShareState, *, logger: Any) -> None:
    if state.rc_from_url or not state.share_code or state.receive_code:
        return
    try:
        receive_code = ""
        if state.cached_strong and str(state.cached_strong.get("receive_code") or "").strip():
            receive_code = str(state.cached_strong.get("receive_code") or "").strip()
        elif state.cached_weak and str(state.cached_weak.get("receive_code") or "").strip():
            receive_code = str(state.cached_weak.get("receive_code") or "").strip()
        if receive_code:
            state.receive_code = receive_code
            state.rc_from_cache = True
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 捕获到异常（已抑制，不中断流程）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )


def _log_prepare_cache_step(state: ResolveShareState, *, biz: Any) -> None:
    biz.step(
        "解析分享码并加载缓存映射",
        i=2,
        total=7,
        分享码=state.share_code_hash,
        已有提取码=bool(state.receive_code),
        提取码来自链接=bool(state.rc_from_url),
        提取码来自缓存=bool(state.rc_from_cache),
        命中缓存类型=("strong" if bool(state.cached_strong) else ("weak" if bool(state.cached_weak) else "none")),
        命中强缓存=bool(state.cached_strong),
        命中弱缓存=bool(state.cached_weak),
    )


async def prepare_share_resolution(
    command: ResolveShareCommand,
    state: ResolveShareState,
    *,
    init_db_func: Any,
    cleanup_pending_func: Any,
    get_mapping_func: Any,
    share115_factory: Any,
    tmdb_factory: Any,
    biz: Any,
    logger: Any,
) -> dict[str, Any] | None:
    await asyncio.to_thread(init_db_func)
    _log_prepare_start(command, state, biz=biz)
    _warm_tmdb_factory(command, tmdb_factory=tmdb_factory, logger=logger)
    sh = share115_factory()

    await _cleanup_pending(command, state, cleanup_pending_func=cleanup_pending_func, logger=logger)

    command.share_url = str(command.share_url or "").strip()
    if not command.share_url:
        return _empty_url_branch(state)

    _parse_share_url_into_state(command, state, sh)
    await _load_cached_mapping(state, get_mapping_func=get_mapping_func)
    _apply_cached_receive_code(state, logger=logger)

    _log_prepare_cache_step(state, biz=biz)
    return None


__all__ = ["prepare_share_resolution"]
