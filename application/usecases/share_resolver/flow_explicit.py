from __future__ import annotations

import time
from typing import Any

from .flow_types import ResolveShareCommand, ResolveShareState, build_finalize_branch_payload, share_evidence_state_from_payload


async def resolve_explicit_flow(
    command: ResolveShareCommand,
    state: ResolveShareState,
    *,
    tmdb_detail_safe_func: Any,
    fetch_share_evidence_func: Any,
    biz: Any,
    logger: Any,
) -> dict[str, Any]:
    media_type = "tv" if command.season_hint is not None else "movie"
    try:
        cached = state.cached_strong or state.cached_weak
        cached_mt = str((cached or {}).get("media_type") or "").strip().lower() if isinstance(cached, dict) else ""
        if cached_mt in {"movie", "tv"}:
            media_type = cached_mt
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 捕获到异常（已抑制，不中断流程）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )

    try:
        t_det = time.perf_counter()
        detail = await tmdb_detail_safe_func(int(command.explicit_tmdb_id), timeout=3.0)
        state.timer.mark("tmdb_detail", t_det)
        detail_mt = str((detail or {}).get("media_type") or "").strip().lower() if isinstance(detail, dict) else ""
        if detail_mt in {"movie", "tv"}:
            media_type = detail_mt
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 捕获到异常（已抑制，不中断流程）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )

    if state.share_code:
        try:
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
        except Exception as exc:
            logger.warn_once(
                "TG 机器人：share snap (explicit tmdb) 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                exc=exc,
            )

    try:
        biz.ok(
            "使用显式 TMDB ID：跳过检索",
            TMDBID=int(command.explicit_tmdb_id),
            类型=media_type,
            分享码=state.share_code_hash,
            已有提取码=bool(state.receive_code),
            文件指纹=(state.file_sig or ""),
        )
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 捕获到异常（已抑制，不中断流程）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )

    return build_finalize_branch_payload(
        kind="explicit",
        tmdb_id=int(command.explicit_tmdb_id),
        media_type=media_type,
        from_source="explicit",
        note="✅ 分享识别流程结束（显式 TMDB 分支）",
        finish_tmdb_id=int(command.explicit_tmdb_id),
        finish_media_type=media_type,
    )


__all__ = ["resolve_explicit_flow"]
