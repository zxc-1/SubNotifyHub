from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger
from core.time_utils import utc_now_iso_z
from crawler.db.state import merge_source_cursor, update_source_cursor_max_int
from crawler.pipeline import job_cursor_state
from crawler.pipeline.candidate_stage import DiscoverJobState
from crawler.pipeline.discover_stage import DiscoverJobContext

biz = get_biz_logger(__name__)


def _merge_observability_warnings(
    context: DiscoverJobContext,
    state: DiscoverJobState,
) -> list[dict[str, str]]:
    warnings: list[dict[str, str]] = []
    for group in (getattr(context, "observability_warnings", []), getattr(state, "observability_warnings", [])):
        for item in group:
            if isinstance(item, dict):
                warnings.append({str(key): str(value) for key, value in item.items() if str(key)})
    return warnings


async def build_discover_result(
    context: DiscoverJobContext,
    state: DiscoverJobState,
    *,
    update_source_cursor_max_int_func=update_source_cursor_max_int,
    merge_source_cursor_func=merge_source_cursor,
    utc_now_iso_z_func=utc_now_iso_z,
) -> dict[str, Any]:
    from crawler.pipeline import job_finalize_flow

    with biz.group("步骤3/3：更新游标与扫描状态", 来源=context.job.source, 模式=context.discover_mode, scope=context.scope):
        if context.discover_mode == "stop_tid" and context.scope:
            try:
                max_tid = job_finalize_flow.max_candidate_tid(state.candidates)
                if max_tid > 0:
                    await update_source_cursor_max_int_func(
                        context.pool,
                        context.job.source,
                        context.scope,
                        "last_tid",
                        max_tid,
                    )
                await merge_source_cursor_func(
                    context.pool,
                    context.job.source,
                    context.scope,
                    {"last_scan_at": utc_now_iso_z_func(timespec="seconds")},
                )
                biz.ok("✅ 游标已更新：下次将从最新位置继续增量扫描。", last_tid=max_tid)
            except Exception as exc:
                biz.warn(
                    "⚠️ 更新游标失败：不会影响本次入库结果，但下次可能会重复扫描旧内容。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    可能原因="crawler_source_state 表缺失/权限不足/数据库写入失败。",
                    建议="检查 SQLite 文件权限与 schema；修复后可再次运行以恢复增量扫描。",
                    exc=exc,
                )
        else:
            biz.info("ℹ️ 本源未启用 stop_tid 游标模式：无需更新游标。", 说明="by_date 或其它模式通常无需维护 last_tid。")

    state.discover_count = len(state.candidates)
    state.cursor = job_cursor_state.build_discover_cursor_snapshot(
        context.job,
        stage="result",
        context=context,
        state=state,
    )

    result = {
        "ok": True,
        "run_id": context.job.run_id or context.job.id,
        "discover_count": state.discover_count,
        "pending_detail_jobs": list(state.pending_detail_jobs),
        "cursor": dict(state.cursor),
        "source": context.job.source,
        "candidates": len(state.candidates),
        "saved": state.saved,
        "detail_enqueued": state.detail_enqueued,
        "offline_enqueued": state.offline_enqueued,
        "errors": state.errors,
    }
    observability_warnings = _merge_observability_warnings(context, state)
    if observability_warnings:
        result["observability_warnings"] = observability_warnings
    return result
