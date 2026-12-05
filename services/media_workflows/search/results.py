"""Bound the durable search projection to public metadata."""

import hmac
import json
from dataclasses import asdict
from hashlib import sha256

from domain.media_workflows.acquisition import SourceCandidate
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceHit, SearchResult, SourceOutcome
from services.media_workflows.search.normalizer import clean_title
from services.media_workflows.search.selector import CandidateDecision
from services.media_workflows.stores.events import timestamp


def source_outcome_view(outcome: SourceOutcome) -> dict:
    return {
        "source_id": outcome.source_id,
        "status": outcome.status,
        "requests": outcome.requests,
        "pages": outcome.pages,
        "truncated": outcome.truncated,
        "error_code": outcome.error_code,
        "retry_at": timestamp(outcome.retry_at_ms),
        "channel_errors": {clean_title(channel)[:100]: reason for channel, reason in list(outcome.channel_errors.items())[:100]},
        "hits_count": len(outcome.hits),
        "user_entry_url": outcome.user_entry_url,
    }


def candidate_view(row: CandidateDecision) -> dict:
    source = row.source
    media = source.evidence
    provider = source.provider_id if isinstance(source, (ResourceHit, SourceCandidate)) else None
    source_ref = getattr(source, "source_ref", {})
    secret_ref = getattr(source, "secret_ref", None) or getattr(source, "magnet_secret_ref", None)
    quality = {key: clean_title(value) for key, value in media.quality.items() if key in {"resolution", "hdr", "video_codec"} and isinstance(value, str)}
    provenance = [
        {**asdict(item), "query": clean_title(item.query) if item.query else None, "channel_id": clean_title(item.channel_id) if item.channel_id else None}
        for item in source.provenance[:32]
    ]
    return {
        "candidate_id": row.candidate_id,
        "resource_kind": row.resource_kind,
        "provider_id": provider,
        "acquisition_mode": row.acquisition_mode,
        "source_hint": provenance[0]["source_id"] if provenance else None,
        "provenance": provenance,
        "media": {"title": clean_title(media.title), "year": media.year, "episodes": [asdict(key) for key in media.episodes], "quality": quality},
        "access_state": source.access_state if isinstance(source, ResourceHit) else "ready",
        "decision": row.decision,
        "reason_code": row.reason_code,
        "estimated_unlock_cost": source_ref.get("estimated_unlock_cost"),
        "secret_configured": bool(secret_ref),
        "verification_stage": "post_download" if row.resource_kind == "magnet" else "pre_transfer" if row.resource_kind == "share" else None,
        "quality_decision": asdict(row.quality_decision),
    }


def _encoded(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode()


def freeze_result(
    result: SearchResult,
    candidates: tuple[CandidateDecision, ...],
    *,
    effective_sources: list[str],
    policy_revision: int,
    enable_rapid: bool,
    selection_status: str,
    expires_at_ms: int,
    max_candidates: int,
    max_bytes: int,
) -> dict:
    unchecked = sum(decision.reason_code == "SEARCH_VALIDATION_BUDGET_EXCEEDED" for decision in candidates)
    output = {
        "search_status": result.status,
        "selection_status": selection_status,
        "effective_sources": effective_sources,
        "policy_revision": policy_revision,
        "enable_rapid": enable_rapid,
        "source_outcomes": [source_outcome_view(source) for source in result.outcomes],
        "counts": {"hits": len(result.hits), "candidates": 0, "accepted": 0, "rejected": 0, "review": 0, "unavailable": 0},
        "truncated": result.truncated or unchecked > 0,
        "expires_at": timestamp(expires_at_ms),
        "expires_at_ms": expires_at_ms,
        "candidates": [],
    }
    if unchecked:
        output["counts"]["validation_unchecked"] = unchecked
    current_bytes = len(_encoded(output))
    if current_bytes > max_bytes:
        raise MediaWorkflowError("SEARCH_RESULT_BUDGET_EXCEEDED", "Required search diagnostics exceed result budget")
    for decision in candidates[:max_candidates]:
        row = candidate_view(decision)
        row_bytes = len(_encoded(row)) + 2 * bool(output["candidates"])
        if current_bytes + row_bytes + 32 > max_bytes:
            break
        current_bytes += row_bytes
        output["candidates"].append(row)
        output["counts"]["candidates"] += 1
        output["counts"][row["decision"]] += 1
    if output["counts"]["candidates"] < len(candidates):
        output["truncated"] = True
        output["selection_status"] = "partial"
    return output


def partial_search_reason(result: SearchResult, frozen: dict, candidates) -> tuple[str, str]:
    """The code and reason a partially successful search job records: an unfinished source first, then resources
    left for review, then truncation alone. Skipped sources (disabled, not configured for this media) do not count.
    """
    active = [source for source in result.outcomes if source.status != "skipped"]
    if unfinished := [source for source in active if source.error_code]:
        return unfinished[0].error_code, f"{len(active)} 个来源里有 {len(unfinished)} 个没有完整返回结果"
    if pending := [row for row in candidates if row.decision in {"review", "unavailable"}]:
        return pending[0].reason_code or "SEARCH_INCOMPLETE", f"{len(pending)} 个资源需要人工确认"
    if result.truncated:
        return "SEARCH_HIT_BUDGET_EXCEEDED", "搜到的资源超过上限，只看了前面一部分"
    return "SEARCH_CANDIDATES_TRUNCATED", f"候选资源太多，只保留了前 {frozen['counts']['candidates']} 个"


def _cursor(job_id: str, revision: int, decision: str | None, resource_kind: str | None, offset: int) -> str:
    scope = _encoded([job_id, revision, decision, resource_kind, offset])
    return f"{offset}.{sha256(scope).hexdigest()}"


def page_candidates(
    job: dict,
    rows: list[dict],
    *,
    limit: int,
    cursor: str | None,
    decision: str | None,
    resource_kind: str | None,
) -> dict:
    filtered = [row for row in rows if (decision is None or row["decision"] == decision) and (resource_kind is None or row["resource_kind"] == resource_kind)]
    offset = 0
    if cursor:
        start, separator, _ = cursor.partition(".")
        if not separator or not start.isascii() or not start.isdecimal() or len(start) > 9:
            raise MediaWorkflowError("VALIDATION_ERROR", "Invalid search result cursor")
        offset = int(start)
        expected = _cursor(job["job_id"], job["revision"], decision, resource_kind, offset)
        if offset >= len(filtered) or not hmac.compare_digest(cursor, expected):
            raise MediaWorkflowError("VALIDATION_ERROR", "Search result cursor has a different revision or filter")
    items = filtered[offset : offset + limit]
    next_offset = offset + len(items)
    return {
        "items": items,
        "total": len(filtered),
        "next_cursor": _cursor(job["job_id"], job["revision"], decision, resource_kind, next_offset) if next_offset < len(filtered) else None,
    }
