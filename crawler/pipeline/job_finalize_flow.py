from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger
from core.suppress import suppress
from crawler.models.types import Item
from crawler.pipeline.job_prepare_flow import DetailJobContext

biz = get_biz_logger(__name__)


def max_candidate_tid(candidates: list[Any]) -> int:
    max_tid = 0
    for cand in candidates:
        if str(getattr(cand, "external_id", "") or "").isdigit():
            max_tid = max(max_tid, int(str(getattr(cand, "external_id", "") or "0")))
    return max_tid


async def finalize_detail_job_success(context: DetailJobContext, item: Item, tid_str: str) -> None:
    from crawler.pipeline import run_job as run_job_module

    try:
        materialized_fetch_meta = run_job_module._extract_fetch_meta(item.raw if isinstance(item.raw, dict) else {}) or context.fetch_meta_candidate
        await run_job_module.upsert_discovered(
            context.pool,
            key=context.discovered_key,
            detail_url=str(context.candidate.detail_url or "").strip() or None,
            external_id=str(context.candidate.external_id or "").strip() or None,
            title=context.title,
            publish_date=context.publish_date,
            website=context.website,
            section=str(context.candidate_meta.get("section") or "").strip() or None,
            category=str(context.candidate_meta.get("category") or "").strip() or None,
            preview_images=None,
            raw={
                "source": context.job.source,
                "candidate_meta": run_job_module._clean_meta_for_detail(context.candidate_meta),
                "fetch_meta": materialized_fetch_meta,
            },
            status="materialized",
            tid=int(tid_str),
        )
    except Exception as exc:
        suppress(site="crawler/detail_job:mark_materialized", exc=exc, logger=biz, fallback=None)


async def finalize_detail_job_failure(context: DetailJobContext, exc: Exception) -> None:
    from crawler.pipeline import run_job as run_job_module

    try:
        await run_job_module.upsert_discovered(
            context.pool,
            key=context.discovered_key,
            detail_url=str(context.candidate.detail_url or "").strip() or None,
            external_id=str(context.candidate.external_id or "").strip() or None,
            title=context.title,
            publish_date=context.publish_date,
            website=context.website,
            section=str(context.candidate_meta.get("section") or "").strip() or None,
            category=str(context.candidate_meta.get("category") or "").strip() or None,
            preview_images=None,
            raw={"source": context.job.source, "fetch_meta": context.fetch_meta_candidate},
            status="failed",
            last_error=str(exc)[:800],
        )
    except Exception as mark_exc:
        suppress(site="crawler/detail_job:mark_failed", exc=mark_exc, logger=biz, fallback=None)


async def build_detail_job_result(context: DetailJobContext) -> dict[str, Any]:
    return {"source": context.job.source, "kind": "detail", "saved": 1, "offline_enqueued": 0}
