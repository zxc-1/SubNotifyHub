from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.logging import get_biz_logger
from core.suppress import suppress
from crawler.db.sqlite import SQLitePool
from crawler.db.state import get_source_cursor
from crawler.models.types import Candidate, CrawlJob
from crawler.pipeline import job_cursor_state, job_persist_flow
from crawler.plugins import get_plugins

biz = get_biz_logger(__name__)


def _observability_warning(*, site: str, reason: str, exc: Exception) -> dict[str, str]:
    return {
        "site": site,
        "reason": reason,
        "error": str(exc)[:300],
    }


@dataclass(slots=True)
class DiscoverJobContext:
    pool: SQLitePool
    job: CrawlJob
    ctx: dict[str, Any]
    plugin: Any
    params: dict[str, Any]
    discover_mode: str
    scope: str
    plugin_ctx: dict[str, Any] = field(default_factory=dict)
    observability_warnings: list[dict[str, str]] = field(default_factory=list)


async def _inject_stop_tid_cursor(
    pool: SQLitePool,
    job: CrawlJob,
    params: dict[str, Any],
    *,
    discover_mode: str,
    scope: str,
) -> None:
    if discover_mode != "stop_tid" or not scope or str(params.get("stop_tid") or "").strip():
        return
    try:
        cursor = await get_source_cursor(pool, job.source, scope)
        last_tid = int(cursor.get("last_tid") or 0)
        if last_tid > 0:
            params["stop_tid"] = last_tid
            biz.detail(
                "ℹ️ 已注入 stop_tid 游标：用于增量采集（避免重复翻旧帖）。",
                来源=job.source,
                scope=scope,
                stop_tid=last_tid,
            )
    except Exception as exc:
        biz.warn(
            "⚠️ 读取 stop_tid 游标失败：将退化为从第一页开始扫描（可能更慢，但仍可工作）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            来源=job.source,
            scope=scope,
            可能原因="crawler_source_state 表缺失/权限不足/数据库临时抖动。",
            建议="检查 crawler schema 是否完整，以及 SQLite 连接是否稳定。",
            exc=exc,
        )


def _build_discover_plugin_ctx(pool: SQLitePool, job: CrawlJob, ctx: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    plugin_ctx = dict(ctx)
    plugin_ctx["job"] = job
    plugin_ctx["params"] = params
    plugin_ctx["enqueue_job"] = lambda **kwargs: job_persist_flow.enqueue_job(
        pool=pool,
        plan_id=job.plan_id or None,
        run_id=job.run_id or None,
        plan_name_snapshot=job.plan_name_snapshot or None,
        **kwargs,
    )
    return plugin_ctx


async def prepare_discover_job(
    pool: SQLitePool,
    job: CrawlJob,
    ctx: dict[str, Any],
) -> DiscoverJobContext | dict[str, Any]:
    plugin = get_plugins(ctx).get(job.source)
    if not plugin:
        return {"skipped": True, "reason": "plugin not found", "source": job.source}

    params, discover_mode, scope = job_cursor_state.resolve_discover_cursor_inputs(job)
    await _inject_stop_tid_cursor(pool, job, params, discover_mode=discover_mode, scope=scope)

    observability_warnings: list[dict[str, str]] = []
    try:
        await job_persist_flow.ensure_discovered_table(pool)
    except Exception as exc:
        observability_warnings.append(
            _observability_warning(
                site="crawler/run_job:ensure_discovered_table",
                reason="ensure_discovered_table_failed",
                exc=exc,
            )
        )
        suppress(site="crawler/run_job:ensure_discovered_table", exc=exc, logger=biz, fallback=None)

    return DiscoverJobContext(
        pool=pool,
        job=job,
        ctx=ctx,
        plugin=plugin,
        params=params,
        discover_mode=discover_mode,
        scope=scope,
        plugin_ctx=_build_discover_plugin_ctx(pool, job, ctx, params),
        observability_warnings=observability_warnings,
    )


async def run_plugin_discover(context: DiscoverJobContext) -> list[Candidate]:
    with biz.group("步骤1/3：发现候选", 来源=context.job.source, 参数=context.params):
        biz.step("调用插件 discover() 拉取候选条目列表")
        candidates = await context.plugin.discover(context.plugin_ctx)
        biz.ok(
            "✅ 候选列表已获取。",
            候选数=len(candidates),
            说明="接下来会逐条采集详情并入库；若候选缺少 magnet，将转入 detail 队列重试。",
        )
        return candidates
