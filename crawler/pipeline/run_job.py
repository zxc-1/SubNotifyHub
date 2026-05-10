from __future__ import annotations

import random
from typing import Any

from core.logging import get_biz_logger
from core.time_utils import utc_now_iso_z
from crawler.db.sqlite import SQLitePool
from crawler.db.state import merge_source_cursor, update_source_cursor_max_int
from crawler.models.types import CrawlJob
from crawler.pipeline import candidate_stage, detail_stage, discover_stage, job_stage_runtime, result_summary

biz = get_biz_logger(__name__)


DiscoverJobContext = discover_stage.DiscoverJobContext
DiscoverJobState = candidate_stage.DiscoverJobState
prepare_discover_job = discover_stage.prepare_discover_job
run_plugin_discover = discover_stage.run_plugin_discover
persist_discovered_candidates = candidate_stage.persist_discovered_candidates


async def _schedule_detail_jobs_alias(context, state):
    return await detail_stage.schedule_detail_jobs(context, state)


async def _build_discover_result_alias(context, state):
    return await result_summary.build_discover_result(
        context,
        state,
        update_source_cursor_max_int_func=update_source_cursor_max_int,
        merge_source_cursor_func=merge_source_cursor,
        utc_now_iso_z_func=utc_now_iso_z,
    )


schedule_detail_jobs = _schedule_detail_jobs_alias
build_discover_result = _build_discover_result_alias


def next_backoff_sec(attempt: int) -> int:
    base = min(3600, int(10 * (2 ** max(0, attempt))))
    return base + random.randint(0, 3)


async def run_discover_job(pool: SQLitePool, job: CrawlJob, ctx: dict[str, Any]) -> dict[str, Any]:
    runtime = job_stage_runtime.create_discover_runtime()
    prepared_context: DiscoverJobContext | None = None
    state: DiscoverJobState | None = None

    try:
        job_stage_runtime.mark_discover_stage(runtime, job, stage="prepare")
        prepared = await prepare_discover_job(pool, job, ctx)
        if isinstance(prepared, dict):
            return job_stage_runtime.augment_discover_result(prepared, runtime)

        prepared_context = prepared
        job_stage_runtime.refresh_discover_cursor(runtime, job, context=prepared_context)

        state = DiscoverJobState()

        job_stage_runtime.mark_discover_stage(runtime, job, stage="discover", context=prepared_context, state=state)
        state.candidates = await run_plugin_discover(prepared_context)

        job_stage_runtime.mark_discover_stage(runtime, job, stage="persist", context=prepared_context, state=state)
        await persist_discovered_candidates(prepared_context, state)

        job_stage_runtime.mark_discover_stage(runtime, job, stage="schedule", context=prepared_context, state=state)
        await schedule_detail_jobs(prepared_context, state)

        job_stage_runtime.mark_discover_stage(runtime, job, stage="result", context=prepared_context, state=state)
        result = await build_discover_result(prepared_context, state)
        return job_stage_runtime.augment_discover_result(result, runtime)
    except Exception as exc:
        job_stage_runtime.attach_discover_failure(
            exc,
            runtime,
            job,
            context=prepared_context,
            state=state,
        )
        raise


async def run_detail_job(pool: SQLitePool, job: CrawlJob, ctx: dict[str, Any]) -> dict[str, Any]:
    """Run one detail job (retryable) with step-by-step logs."""
    from crawler.pipeline import job_finalize_flow, job_persist_flow, job_prepare_flow

    prepared = await job_prepare_flow.prepare_detail_job(pool, job, ctx)
    if isinstance(prepared, dict):
        return prepared

    with biz.group("详情任务：采集并入库", 来源=job.source, 外部ID=prepared.candidate.external_id or "", 详情URL=prepared.candidate.detail_url or ""):
        item = None
        try:
            biz.step("调用插件 fetch_detail() 解析详情页")
            item = await prepared.plugin.fetch_detail(prepared.plugin_ctx, prepared.candidate)
            biz.step("下载封面（如有）并写入数据库")
            tid_str = await job_persist_flow.persist_detail_item(prepared, item)
            await job_finalize_flow.finalize_detail_job_success(prepared, item, tid_str)
            biz.ok("✅ 详情入库完成。")
        except Exception as exc:
            await job_finalize_flow.finalize_detail_job_failure(prepared, exc, item=item)
            raise

    return await job_finalize_flow.build_detail_job_result(prepared)


async def run_job(pool: SQLitePool, job: CrawlJob, ctx: dict[str, Any]) -> dict[str, Any]:
    if job.kind == "discover":
        return await run_discover_job(pool, job, ctx)
    if job.kind == "detail":
        return await run_detail_job(pool, job, ctx)
    return {"skipped": True}
