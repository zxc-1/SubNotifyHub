from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.logging import get_biz_logger
from core.suppress import suppress
from crawler.db.sqlite import SQLitePool
from crawler.models.types import Candidate, CrawlJob
from crawler.pipeline import detail_trace, job_persist_flow
from crawler.plugins import get_plugins

biz = get_biz_logger(__name__)


def _observability_warning(*, site: str, reason: str, exc: Exception) -> dict[str, str]:
    return {
        "site": site,
        "reason": reason,
        "error": str(exc)[:300],
    }


@dataclass(slots=True)
class DetailJobContext:
    pool: SQLitePool
    job: CrawlJob
    ctx: dict[str, Any]
    plugin: Any
    params: dict[str, Any]
    candidate: Candidate
    plugin_ctx: dict[str, Any]
    detail_trace_collector: Any
    discovered_key: str
    candidate_meta: dict[str, Any]
    fetch_meta_candidate: dict[str, Any]
    title: str
    publish_date: Any
    website: str | None
    observability_warnings: list[dict[str, str]] = field(default_factory=list)


async def prepare_detail_job(pool: SQLitePool, job: CrawlJob, ctx: dict[str, Any]) -> DetailJobContext | dict[str, Any]:
    plugins = get_plugins(ctx)
    plugin = plugins.get(job.source)
    if not plugin:
        return {"skipped": True, "reason": "plugin not found", "source": job.source}

    params = job.params or {}
    if not isinstance(params, dict):
        params = {"_raw": params}

    raw_candidate = params.get("candidate") or {}
    if not isinstance(raw_candidate, dict):
        raw_candidate = {"_raw": raw_candidate}

    candidate = Candidate(
        external_id=str(raw_candidate.get("external_id") or ""),
        detail_url=str(raw_candidate.get("detail_url") or ""),
        meta=dict(raw_candidate.get("meta") or {}) if isinstance(raw_candidate.get("meta") or {}, dict) else {},
    )

    plugin_ctx = dict(ctx)
    plugin_ctx["job"] = job
    plugin_ctx["params"] = params
    plugin_ctx["detail_trace_collector"] = detail_trace.get_detail_trace_collector(plugin_ctx)
    plan_id = job.plan_id or None
    run_id = job.run_id or None
    plan_name = job.plan_name_snapshot or None
    plugin_ctx["enqueue_job"] = lambda **kwargs: job_persist_flow.enqueue_job(
        pool=pool,
        plan_id=plan_id,
        run_id=run_id,
        plan_name_snapshot=plan_name,
        **kwargs,
    )

    observability_warnings: list[dict[str, str]] = []
    try:
        await job_persist_flow.ensure_discovered_table(pool)
    except Exception as exc:
        observability_warnings.append(
            _observability_warning(
                site="crawler/detail_job:ensure_discovered_table",
                reason="ensure_discovered_table_failed",
                exc=exc,
            )
        )
        suppress(site="crawler/detail_job:ensure_discovered_table", exc=exc, logger=biz, fallback=None)

    candidate_meta = candidate.meta or {}
    fetch_meta_candidate = job_persist_flow.extract_fetch_meta(candidate_meta)
    title = str(candidate_meta.get("title") or candidate_meta.get("name") or candidate_meta.get("subject") or candidate.external_id or "").strip() or str(
        candidate.external_id or ""
    )
    publish_date = candidate_meta.get("publish_date") or candidate_meta.get("date") or None
    website = str(candidate_meta.get("website") or job.source or "").strip() or None
    discovered_key = job_persist_flow.build_discovered_key(
        detail_url=str(candidate.detail_url or "").strip() or None,
        source=website,
        external_id=str(candidate.external_id or "").strip() or None,
        title=title,
        publish_date=publish_date,
    )

    return DetailJobContext(
        pool=pool,
        job=job,
        ctx=ctx,
        plugin=plugin,
        params=params,
        candidate=candidate,
        plugin_ctx=plugin_ctx,
        detail_trace_collector=plugin_ctx["detail_trace_collector"],
        discovered_key=discovered_key,
        candidate_meta=candidate_meta,
        fetch_meta_candidate=fetch_meta_candidate,
        title=title,
        publish_date=publish_date,
        website=website,
        observability_warnings=observability_warnings,
    )
