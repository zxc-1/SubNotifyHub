from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass, field
from typing import Any

from core.logging import get_biz_logger
from core.suppress import suppress
from core.time_utils import utc_now_iso_z
from crawler.db.sqlite import SQLitePool
from crawler.db.state import get_source_cursor, merge_source_cursor, update_source_cursor_max_int
from crawler.models.types import Candidate, CrawlJob
from crawler.pipeline import job_cursor_state, job_persist_flow, job_stage_runtime
from crawler.pipeline.item_upsert import upsert_item
from crawler.plugins import get_plugins

biz = get_biz_logger(__name__)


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


@dataclass(slots=True)
class DiscoverJobState:
    candidates: list[Candidate] = field(default_factory=list)
    pending_detail_jobs: list[dict[str, Any]] = field(default_factory=list)
    saved: int = 0
    detail_enqueued: int = 0
    offline_enqueued: int = 0
    errors: int = 0


_CTRL_RE = re.compile(r"[\x00-\x1F\x7F]")


def _clean_section_name(name: str) -> str:
    """Normalize section/category names before storing.

    - trims
    - removes control characters
    - collapses whitespace
    - caps length (avoid category pollution)
    """
    s = str(name or "").strip()
    if not s:
        return ""
    s = _CTRL_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > 64:
        s = s[:64]
    return s


def next_backoff_sec(attempt: int) -> int:
    base = min(3600, int(10 * (2 ** max(0, attempt))))
    return base + random.randint(0, 3)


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

    try:
        await job_persist_flow.ensure_discovered_table(pool)
    except Exception as exc:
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


async def _mark_discover_heartbeat(
    context: DiscoverJobContext,
    *,
    progress_done: int,
    progress_total: int,
    site: str,
) -> None:
    try:
        from crawler.queue.jobs import mark_heartbeat

        await mark_heartbeat(context.pool, context.job.id, progress_done=progress_done, progress_total=progress_total)
    except Exception as exc:
        suppress(site=site, exc=exc, logger=biz, fallback=None)


def _build_candidate_record(job: CrawlJob, cand: Candidate) -> dict[str, Any]:
    meta = cand.meta or {}
    meta_clean = job_persist_flow.clean_meta_for_detail(meta)
    fetch_meta = job_persist_flow.extract_fetch_meta(meta)
    title = str(meta.get("title") or meta.get("name") or meta.get("subject") or cand.external_id or "").strip() or str(cand.external_id or "")
    publish_date = meta.get("publish_date") or meta.get("date") or None
    website = str(meta.get("website") or job.source or "").strip() or None
    section = str(meta.get("section") or "").strip() or None
    category = str(meta.get("category") or "").strip() or None
    previews = meta.get("preview_urls") if isinstance(meta.get("preview_urls"), list) else None
    preview_images = (
        json.dumps([str(x).strip() for x in (previews or []) if str(x).strip()], ensure_ascii=False)
        if previews
        else (str(meta.get("preview_images") or "").strip() or None)
    )
    detail_url = str(cand.detail_url or "").strip() or None
    external_id = str(cand.external_id or "").strip() or None
    return {
        "detail_url": detail_url,
        "external_id": external_id,
        "meta": meta,
        "meta_clean": meta_clean,
        "fetch_meta": fetch_meta,
        "title": title,
        "publish_date": publish_date,
        "website": website,
        "section": section,
        "category": category,
        "preview_images": preview_images,
        "dkey": job_persist_flow.build_discovered_key(
            detail_url=detail_url,
            website=website,
            external_id=external_id,
            title=title,
            publish_date=publish_date,
        ),
    }


def _build_discovered_raw(
    source: str,
    record: dict[str, Any],
    *,
    fetch_meta: dict[str, Any] | None = None,
    include_candidate_meta: bool,
) -> dict[str, Any]:
    raw = {"source": source, "fetch_meta": fetch_meta or record["fetch_meta"]}
    if include_candidate_meta:
        raw["candidate_meta"] = record["meta_clean"]
    return raw


async def _upsert_candidate_stage(
    context: DiscoverJobContext,
    record: dict[str, Any],
    *,
    status: str,
    tid: int | None = None,
    last_error: str | None = None,
    fetch_meta: dict[str, Any] | None = None,
    include_candidate_meta: bool = True,
    use_record_preview: bool = True,
) -> None:
    await job_persist_flow.upsert_discovered(
        context.pool,
        key=record["dkey"],
        detail_url=record["detail_url"],
        external_id=record["external_id"],
        title=record["title"],
        publish_date=record["publish_date"],
        website=record["website"],
        section=record["section"],
        category=record["category"],
        preview_images=record["preview_images"] if use_record_preview else None,
        raw=_build_discovered_raw(
            context.job.source,
            record,
            fetch_meta=fetch_meta,
            include_candidate_meta=include_candidate_meta,
        ),
        status=status,
        tid=tid,
        last_error=last_error,
    )


def _candidate_needs_detail(record: dict[str, Any]) -> bool:
    return (not str(record["meta"].get("magnet") or "").strip()) and bool(str(record["meta"].get("fetch_url") or "").strip())


def _detail_candidate_params(cand: Candidate, record: dict[str, Any]) -> dict[str, Any]:
    return {
        "candidate": {
            "external_id": cand.external_id,
            "detail_url": cand.detail_url,
            "meta": record["meta_clean"],
        }
    }


def _primary_detail_queue(plugin: Any) -> str:
    return getattr(plugin, "prefer_detail_queue", "http")


def _fallback_detail_queue(plugin: Any) -> str:
    return getattr(plugin, "prefer_detail_queue", getattr(plugin, "prefer_queue", "http"))


def _append_pending_detail_job(
    state: DiscoverJobState,
    context: DiscoverJobContext,
    cand: Candidate,
    record: dict[str, Any],
    *,
    reason: str,
) -> None:
    state.pending_detail_jobs.append(
        {
            "reason": reason,
            "queue": _primary_detail_queue(context.plugin) if reason == "missing_magnet" else _fallback_detail_queue(context.plugin),
            "fallback_queue": _fallback_detail_queue(context.plugin),
            "params": _detail_candidate_params(cand, record),
            "external_id": str(cand.external_id or ""),
            "record": record,
        }
    )


async def _enqueue_context_job(
    context: DiscoverJobContext,
    *,
    queue: str,
    kind: str,
    params: dict[str, Any],
) -> None:
    await context.plugin_ctx["enqueue_job"](queue=queue, source=context.job.source, kind=kind, params=params)


async def _materialize_candidate(context: DiscoverJobContext, record: dict[str, Any], cand: Candidate) -> str:
    from crawler.pipeline import job_persist_flow

    with biz.group("采集详情并入库", 外部ID=str(getattr(cand, "external_id", "") or "")):
        biz.step("调用插件 fetch_detail() 解析详情页", 详情URL=str(getattr(cand, "detail_url", "") or ""))
        item = await context.plugin.fetch_detail(context.plugin_ctx, cand)

        biz.step("下载封面（如有）并写入数据库")
        await job_persist_flow.download_cover_if_needed(context.ctx, item)
        tid_str = await upsert_item(context.pool, item)

        try:
            materialized_fetch_meta = job_persist_flow.extract_fetch_meta(item.raw if isinstance(item.raw, dict) else {}) or record["fetch_meta"]
            await _upsert_candidate_stage(
                context,
                record,
                status="materialized",
                tid=int(tid_str),
                fetch_meta=materialized_fetch_meta,
            )
        except Exception as exc:
            suppress(site="crawler/run_job:mark_materialized", exc=exc, logger=biz, fallback=None)
        return tid_str


async def _handle_candidate_failure(
    context: DiscoverJobContext,
    state: DiscoverJobState,
    cand: Candidate,
    record: dict[str, Any],
    exc: Exception,
) -> None:
    state.errors += 1
    try:
        await _upsert_candidate_stage(
            context,
            record,
            status="failed",
            last_error=str(exc)[:800],
            include_candidate_meta=False,
            use_record_preview=False,
        )
    except Exception as mark_exc:
        suppress(site="crawler/run_job:mark_discovered_failed", exc=mark_exc, logger=biz, fallback=None)

    _append_pending_detail_job(state, context, cand, record, reason="candidate_failure")
    biz.warn(
        "⚠️ 候选条目处理失败：已记录错误并尝试转入 detail 队列重试，其它候选将继续处理。",
        来源=context.job.source,
        外部ID=str(getattr(cand, "external_id", "") or ""),
        可能原因="站点结构变化/网络波动/反爬拦截/解析规则不兼容。",
        建议="查看异常栈定位具体字段；若持续失败，先手动打开详情页确认 HTML 是否变化。",
        exc=exc,
    )


async def _process_discover_candidate(
    context: DiscoverJobContext,
    state: DiscoverJobState,
    cand: Candidate,
) -> bool:
    biz.step(
        "处理候选条目",
        外部ID=str(getattr(cand, "external_id", "") or ""),
        详情URL=str(getattr(cand, "detail_url", "") or ""),
    )
    record = _build_candidate_record(context.job, cand)
    try:
        try:
            await _upsert_candidate_stage(context, record, status="discovered")
        except Exception as exc:
            suppress(site="crawler/run_job:upsert_discovered", exc=exc, logger=biz, fallback=None)

        if _candidate_needs_detail(record):
            try:
                await _upsert_candidate_stage(context, record, status="detail_queued")
            except Exception as exc:
                suppress(site="crawler/run_job:mark_detail_queued", exc=exc, logger=biz, fallback=None)
            _append_pending_detail_job(state, context, cand, record, reason="missing_magnet")
            return True

        await _materialize_candidate(context, record, cand)
        state.saved += 1
        biz.ok("✅ 入库完成。", 入库数=state.saved)
        return False
    except Exception as exc:
        await _handle_candidate_failure(context, state, cand, record, exc)
        return False


async def persist_discovered_candidates(context: DiscoverJobContext, state: DiscoverJobState) -> None:
    total = len(state.candidates)
    await _mark_discover_heartbeat(
        context,
        progress_done=0,
        progress_total=total,
        site="crawler/run_job:heartbeat_init",
    )

    with biz.group("步骤2/3：处理候选并入库", 来源=context.job.source, 候选数=total):
        if total == 0:
            biz.warn(
                "⚠️ 本轮未发现任何候选：任务将直接结束。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                可能原因="站点无新内容/站点结构改版导致解析失败/网络被拦截/代理失效。",
                建议="先在 UI 的日志页查看插件解析输出；必要时开启 BIZ_DETAIL=NSFW 查看更细节的请求/解析过程。",
            )

        for index, cand in enumerate(state.candidates, 1):
            queued_for_detail = await _process_discover_candidate(context, state, cand)
            if not queued_for_detail and (index == total or index % 10 == 0):
                await _mark_discover_heartbeat(
                    context,
                    progress_done=index,
                    progress_total=total,
                    site="crawler/run_job:heartbeat_progress",
                )


async def _handle_missing_magnet_enqueue_failure(
    context: DiscoverJobContext,
    state: DiscoverJobState,
    pending: dict[str, Any],
    exc: Exception,
) -> None:
    state.errors += 1
    try:
        await _upsert_candidate_stage(
            context,
            pending["record"],
            status="failed",
            last_error=str(exc)[:800],
            include_candidate_meta=False,
            use_record_preview=False,
        )
    except Exception as mark_exc:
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


async def build_discover_result(context: DiscoverJobContext, state: DiscoverJobState) -> dict[str, Any]:
    from crawler.pipeline import job_finalize_flow

    with biz.group("步骤3/3：更新游标与扫描状态", 来源=context.job.source, 模式=context.discover_mode, scope=context.scope):
        if context.discover_mode == "stop_tid" and context.scope:
            try:
                max_tid = job_finalize_flow.max_candidate_tid(state.candidates)
                if max_tid > 0:
                    await update_source_cursor_max_int(context.pool, context.job.source, context.scope, "last_tid", max_tid)
                await merge_source_cursor(
                    context.pool,
                    context.job.source,
                    context.scope,
                    {"last_scan_at": utc_now_iso_z(timespec="seconds")},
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

    return {
        "source": context.job.source,
        "candidates": len(state.candidates),
        "saved": state.saved,
        "detail_enqueued": state.detail_enqueued,
        "offline_enqueued": state.offline_enqueued,
        "errors": state.errors,
    }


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
        try:
            biz.step("调用插件 fetch_detail() 解析详情页")
            item = await prepared.plugin.fetch_detail(prepared.plugin_ctx, prepared.candidate)
            biz.step("下载封面（如有）并写入数据库")
            tid_str = await job_persist_flow.persist_detail_item(prepared, item)
            await job_finalize_flow.finalize_detail_job_success(prepared, item, tid_str)
            biz.ok("✅ 详情入库完成。")
        except Exception as exc:
            await job_finalize_flow.finalize_detail_job_failure(prepared, exc)
            raise

    return await job_finalize_flow.build_detail_job_result(prepared)


async def run_job(pool: SQLitePool, job: CrawlJob, ctx: dict[str, Any]) -> dict[str, Any]:
    if job.kind == "discover":
        return await run_discover_job(pool, job, ctx)
    if job.kind == "detail":
        return await run_detail_job(pool, job, ctx)
    return {"skipped": True}
