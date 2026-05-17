from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger
from core.suppress import suppress
from crawler.pipeline import candidate_stage
from crawler.pipeline.candidate_stage import DiscoverJobState
from crawler.pipeline.discover_stage import DiscoverJobContext

biz = get_biz_logger(__name__)


def _observability_warning(
    *,
    site: str,
    reason: str,
    exc: Exception,
    external_id: str | None = None,
    status: str | None = None,
) -> dict[str, str]:
    warning = {
        "site": site,
        "reason": reason,
        "error": str(exc)[:300],
    }
    if str(external_id or "").strip():
        warning["external_id"] = str(external_id or "").strip()
    if str(status or "").strip():
        warning["status"] = str(status or "").strip()
    return warning


async def _enqueue_context_job(
    context: DiscoverJobContext,
    *,
    queue: str,
    kind: str,
    params: dict[str, Any],
) -> None:
    await context.plugin_ctx["enqueue_job"](queue=queue, source=context.job.source, kind=kind, params=params)


async def _handle_missing_magnet_enqueue_failure(
    context: DiscoverJobContext,
    state: DiscoverJobState,
    pending: dict[str, Any],
    exc: Exception,
) -> None:
    state.errors += 1
    try:
        await candidate_stage.mark_discovered_candidate_failed(
            context,
            pending["record"],
            last_error=str(exc),
        )
    except Exception as mark_exc:
        state.observability_warnings.append(
            _observability_warning(
                site="crawler/run_job:mark_discovered_failed",
                reason="mark_discovered_failed_failed",
                exc=mark_exc,
                external_id=str(pending.get("external_id") or ""),
                status="failed",
            )
        )
        suppress(site="crawler/run_job:mark_discovered_failed", exc=mark_exc, logger=biz, fallback=None)

    try:
        await _enqueue_context_job(
            context,
            queue=pending["fallback_queue"],
            kind="detail",
            params=pending["params"],
        )
        state.detail_enqueued += 1
    except Exception as fallback_exc:
        state.observability_warnings.append(
            _observability_warning(
                site="crawler/run_job:enqueue_detail_fallback",
                reason="enqueue_detail_fallback_failed",
                exc=fallback_exc,
                external_id=str(pending.get("external_id") or ""),
                status="detail_retry",
            )
        )
        suppress(site="crawler/run_job:enqueue_detail_fallback", exc=fallback_exc, logger=biz, fallback=None)

    biz.warn(
        "⚠️ 候选条目处理失败：已记录错误并尝试转入 detail 队列重试，其它候选将继续处理。",
        来源=context.job.source,
        外部ID=pending["external_id"],
        可能原因="站点结构变化/网络波动/反爬拦截/解析规则不兼容。",
        建议="查看异常栈定位具体字段；若持续失败，先手动打开详情页确认 HTML 是否变化。",
        exc=exc,
    )


async def schedule_detail_jobs(context: DiscoverJobContext, state: DiscoverJobState) -> None:
    for pending in state.pending_detail_jobs:
        try:
            await _enqueue_context_job(
                context,
                queue=pending["queue"],
                kind="detail",
                params=pending["params"],
            )
            state.detail_enqueued += 1
            if pending["reason"] == "missing_magnet":
                biz.ok(
                    "✅ 已转入 detail 队列：候选缺少 magnet，需要详情页二次解析。",
                    外部ID=pending["external_id"],
                    队列=pending["queue"],
                )
        except Exception as exc:
            if pending["reason"] == "missing_magnet":
                await _handle_missing_magnet_enqueue_failure(context, state, pending, exc)
            else:
                suppress(site="crawler/run_job:enqueue_detail_fallback", exc=exc, logger=biz, fallback=None)
