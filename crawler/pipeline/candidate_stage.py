from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from core.logging import get_biz_logger
from core.suppress import suppress
from crawler.models.types import Candidate
from crawler.pipeline import job_persist_flow
from crawler.pipeline.discover_stage import DiscoverJobContext
from crawler.pipeline.item_upsert import upsert_item

biz = get_biz_logger(__name__)


@dataclass(slots=True)
class DiscoverJobState:
    candidates: list[Candidate] = field(default_factory=list)
    pending_detail_jobs: list[dict[str, Any]] = field(default_factory=list)
    discover_count: int = 0
    cursor: dict[str, Any] = field(default_factory=dict)
    saved: int = 0
    detail_enqueued: int = 0
    offline_enqueued: int = 0
    errors: int = 0
    observability_warnings: list[dict[str, str]] = field(default_factory=list)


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


def _normalize_keywords(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        kw = str(item or "").strip()
        if not kw or kw in out:
            continue
        out.append(kw)
    return out


def _candidate_matches_keywords(record: dict[str, Any], keywords: list[str]) -> bool:
    kws = _normalize_keywords(keywords)
    if not kws:
        return True
    title = str(record.get("title") or "").strip()
    return any(kw in title for kw in kws)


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


def _build_candidate_record(cand: Candidate, context: DiscoverJobContext) -> dict[str, Any]:
    meta = cand.meta or {}
    meta_clean = job_persist_flow.clean_meta_for_detail(meta)
    fetch_meta = job_persist_flow.extract_fetch_meta(meta)
    title = str(meta.get("title") or meta.get("name") or meta.get("subject") or cand.external_id or "").strip() or str(cand.external_id or "")
    publish_date = meta.get("publish_date") or meta.get("date") or None
    source = str(meta.get("website") or meta.get("source") or context.job.source or "").strip() or None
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
        "source": source,
        "section": section,
        "category": category,
        "preview_images": preview_images,
        "dkey": job_persist_flow.build_discovered_key(
            detail_url=detail_url,
            source=source,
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
    article_id: int | None = None,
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
        source=record["source"],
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
        article_id=article_id,
        last_error=last_error,
    )


async def mark_discovered_candidate_failed(
    context: DiscoverJobContext,
    record: dict[str, Any],
    *,
    last_error: str,
) -> None:
    await _upsert_candidate_stage(
        context,
        record,
        status="failed",
        last_error=last_error[:800],
        include_candidate_meta=False,
        use_record_preview=False,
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


async def _materialize_candidate(
    context: DiscoverJobContext,
    state: DiscoverJobState,
    record: dict[str, Any],
    cand: Candidate,
) -> str:
    with biz.group("采集详情并入库", 外部ID=str(getattr(cand, "external_id", "") or "")):
        biz.step("调用插件 fetch_detail() 解析详情页", 详情URL=str(getattr(cand, "detail_url", "") or ""))
        item = await context.plugin.fetch_detail(context.plugin_ctx, cand)

        biz.step("下载封面（如有）并写入数据库")
        await job_persist_flow.download_cover_if_needed(context.ctx, item)
        article_id_str = await upsert_item(context.pool, item)

        try:
            materialized_fetch_meta = job_persist_flow.extract_fetch_meta(item.raw if isinstance(item.raw, dict) else {}) or record["fetch_meta"]
            await _upsert_candidate_stage(
                context,
                record,
                status="materialized",
                article_id=int(article_id_str),
                fetch_meta=materialized_fetch_meta,
            )
        except Exception as exc:
            state.observability_warnings.append(
                _observability_warning(
                    site="crawler/run_job:mark_materialized",
                    reason="mark_materialized_failed",
                    exc=exc,
                    external_id=str(record.get("external_id") or ""),
                    status="materialized",
                )
            )
            suppress(site="crawler/run_job:mark_materialized", exc=exc, logger=biz, fallback=None)
        return article_id_str


async def _handle_candidate_failure(
    context: DiscoverJobContext,
    state: DiscoverJobState,
    cand: Candidate,
    record: dict[str, Any],
    exc: Exception,
) -> None:
    state.errors += 1
    try:
        await mark_discovered_candidate_failed(context, record, last_error=str(exc))
    except Exception as mark_exc:
        state.observability_warnings.append(
            _observability_warning(
                site="crawler/run_job:mark_discovered_failed",
                reason="mark_discovered_failed_failed",
                exc=mark_exc,
                external_id=str(record.get("external_id") or ""),
                status="failed",
            )
        )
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
    record = _build_candidate_record(cand, context)
    keywords = _normalize_keywords(getattr(context.job, "params", {}).get("keywords"))
    if not _candidate_matches_keywords(record, keywords):
        biz.detail(
            "ℹ️ 候选条目未命中计划关键词，已跳过。",
            来源=context.job.source,
            外部ID=str(getattr(cand, "external_id", "") or ""),
            标题=record["title"],
            keywords=keywords,
        )
        return False
    try:
        try:
            await _upsert_candidate_stage(context, record, status="discovered")
        except Exception as exc:
            state.observability_warnings.append(
                _observability_warning(
                    site="crawler/run_job:upsert_discovered",
                    reason="upsert_discovered_failed",
                    exc=exc,
                    external_id=str(record.get("external_id") or ""),
                    status="discovered",
                )
            )
            suppress(site="crawler/run_job:upsert_discovered", exc=exc, logger=biz, fallback=None)

        if _candidate_needs_detail(record):
            try:
                await _upsert_candidate_stage(context, record, status="detail_queued")
            except Exception as exc:
                state.observability_warnings.append(
                    _observability_warning(
                        site="crawler/run_job:mark_detail_queued",
                        reason="mark_detail_queued_failed",
                        exc=exc,
                        external_id=str(record.get("external_id") or ""),
                        status="detail_queued",
                    )
                )
                suppress(site="crawler/run_job:mark_detail_queued", exc=exc, logger=biz, fallback=None)
            _append_pending_detail_job(state, context, cand, record, reason="missing_magnet")
            return True

        await _materialize_candidate(context, state, record, cand)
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
