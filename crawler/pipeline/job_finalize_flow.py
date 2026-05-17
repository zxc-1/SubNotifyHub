from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger
from core.suppress import suppress
from crawler.models.types import Item
from crawler.pipeline import detail_trace, job_persist_flow
from crawler.pipeline.job_prepare_flow import DetailJobContext

biz = get_biz_logger(__name__)


def _observability_warning(
    *,
    site: str,
    reason: str,
    exc: Exception,
) -> dict[str, str]:
    return {
        "site": site,
        "reason": reason,
        "error": str(exc)[:300],
    }


def _raw_with_observability_warnings(
    raw: dict[str, Any],
    warnings: list[dict[str, str]],
) -> dict[str, Any]:
    if warnings:
        raw["observability_warnings"] = [dict(item) for item in warnings if isinstance(item, dict)]
    return raw


def _annotate_exception_with_observability_warnings(exc: Exception, warnings: list[dict[str, str]]) -> None:
    if not warnings or getattr(exc, "_observability_warning_attached", False):
        return

    normalized = [dict(item) for item in warnings if isinstance(item, dict)]
    exc.observability_warnings = normalized
    summary_bits: list[str] = []
    for item in normalized[:3]:
        site = str(item.get("site") or "").strip()
        reason = str(item.get("reason") or "").strip()
        error = str(item.get("error") or "").strip()
        piece = ":".join(part for part in (site, reason or error) if part)
        if error and reason:
            piece = f"{piece}={error}" if piece else error
        elif error and not piece:
            piece = error
        if piece:
            summary_bits.append(piece)
    if summary_bits:
        base = str(exc)
        suffix = " | observability_warnings=" + "; ".join(summary_bits)
        merged = f"{base}{suffix}" if base else suffix.lstrip(" |")
        exc.args = (merged, *exc.args[1:]) if exc.args else (merged,)
    exc._observability_warning_attached = True


async def _persist_trace_best_effort(context: DetailJobContext) -> None:
    try:
        await detail_trace.persist_detail_trace(
            context.pool,
            job=context.job,
            candidate=context.candidate,
            collector=context.detail_trace_collector,
        )
    except Exception as exc:
        context.observability_warnings.append(
            _observability_warning(
                site="crawler/detail_job:persist_detail_trace",
                reason="detail_trace_persist_failed",
                exc=exc,
            )
        )
        suppress(site="crawler/detail_job:persist_detail_trace", exc=exc, logger=biz, fallback=None)


def max_candidate_tid(candidates: list[Any]) -> int:
    max_tid = 0
    for cand in candidates:
        if str(getattr(cand, "external_id", "") or "").isdigit():
            max_tid = max(max_tid, int(str(getattr(cand, "external_id", "") or "0")))
    return max_tid


async def finalize_detail_job_success(context: DetailJobContext, item: Item, article_id_str: str) -> None:
    await _persist_trace_best_effort(context)
    try:
        materialized_fetch_meta = job_persist_flow.extract_fetch_meta(item.raw if isinstance(item.raw, dict) else {}) or context.fetch_meta_candidate
        await job_persist_flow.upsert_discovered(
            context.pool,
            key=context.discovered_key,
            detail_url=str(context.candidate.detail_url or "").strip() or None,
            external_id=str(context.candidate.external_id or "").strip() or None,
            title=context.title,
            publish_date=context.publish_date,
            source=context.website,
            section=str(context.candidate_meta.get("section") or "").strip() or None,
            category=str(context.candidate_meta.get("category") or "").strip() or None,
            preview_images=None,
            raw=_raw_with_observability_warnings(
                {
                    "source": context.job.source,
                    "candidate_meta": job_persist_flow.clean_meta_for_detail(context.candidate_meta),
                    "fetch_meta": materialized_fetch_meta,
                },
                context.observability_warnings,
            ),
            status="materialized",
            article_id=int(article_id_str),
        )
    except Exception as exc:
        context.observability_warnings.append(
            _observability_warning(
                site="crawler/detail_job:mark_materialized",
                reason="mark_materialized_failed",
                exc=exc,
            )
        )
        suppress(site="crawler/detail_job:mark_materialized", exc=exc, logger=biz, fallback=None)


async def finalize_detail_job_failure(context: DetailJobContext, exc: Exception, item: Item | None = None) -> None:
    await _persist_trace_best_effort(context)
    trace_raw = context.detail_trace_collector.as_raw() if context.detail_trace_collector else {}
    item_raw = item.raw if item is not None and isinstance(item.raw, dict) else {}
    try:
        await job_persist_flow.upsert_discovered(
            context.pool,
            key=context.discovered_key,
            detail_url=str(context.candidate.detail_url or "").strip() or None,
            external_id=str(context.candidate.external_id or "").strip() or None,
            title=context.title,
            publish_date=context.publish_date,
            source=context.website,
            section=str(context.candidate_meta.get("section") or "").strip() or None,
            category=str(context.candidate_meta.get("category") or "").strip() or None,
            preview_images=None,
            raw=_raw_with_observability_warnings(
                {
                    "source": context.job.source,
                    "candidate_meta": job_persist_flow.clean_meta_for_detail(context.candidate_meta),
                    "fetch_meta": context.fetch_meta_candidate,
                    **trace_raw,
                    "item_raw": item_raw,
                },
                context.observability_warnings,
            ),
            status="failed",
            last_error=str(exc)[:800],
        )
    except Exception as mark_exc:
        context.observability_warnings.append(
            _observability_warning(
                site="crawler/detail_job:mark_failed",
                reason="mark_failed_failed",
                exc=mark_exc,
            )
        )
        suppress(site="crawler/detail_job:mark_failed", exc=mark_exc, logger=biz, fallback=None)
    _annotate_exception_with_observability_warnings(exc, context.observability_warnings)


async def build_detail_job_result(context: DetailJobContext) -> dict[str, Any]:
    result = {"source": context.job.source, "kind": "detail", "saved": 1, "offline_enqueued": 0}
    if context.observability_warnings:
        result["observability_warnings"] = [dict(item) for item in context.observability_warnings if isinstance(item, dict)]
    return result
