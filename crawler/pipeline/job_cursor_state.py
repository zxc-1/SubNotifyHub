from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from crawler.models.types import CrawlJob

if TYPE_CHECKING:
    from crawler.pipeline.run_job import DiscoverJobContext, DiscoverJobState


@dataclass(slots=True)
class DiscoverCursorState:
    snapshot: dict[str, Any] = field(default_factory=dict)

    def capture(
        self,
        job: CrawlJob,
        *,
        stage: str,
        context: DiscoverJobContext | None = None,
        state: DiscoverJobState | None = None,
    ) -> None:
        self.snapshot = build_discover_cursor_snapshot(job, stage=stage, context=context, state=state)

    def as_dict(self) -> dict[str, Any]:
        return dict(self.snapshot)


def normalize_discover_params(job: CrawlJob) -> dict[str, Any]:
    raw_params = job.params or {}
    return raw_params if isinstance(raw_params, dict) else {"_raw": raw_params}


def build_stop_tid_scope(source: str, params: dict[str, Any]) -> str:
    if source == "sehuatang":
        section = params.get("section")
        if section is not None and str(section).strip():
            return f"section:{str(section).strip()}"
    return ""


def resolve_discover_cursor_inputs(job: CrawlJob) -> tuple[dict[str, Any], str, str]:
    params = normalize_discover_params(job)
    discover_mode = str(params.get("discover_mode") or "stop_tid").strip() or "stop_tid"
    scope = build_stop_tid_scope(job.source, params)
    return params, discover_mode, scope


def build_discover_cursor_snapshot(
    job: CrawlJob,
    *,
    stage: str,
    context: DiscoverJobContext | None = None,
    state: DiscoverJobState | None = None,
) -> dict[str, Any]:
    snapshot: dict[str, Any] = {"source": job.source, "stage": stage}
    if context is not None:
        discover_mode = str(getattr(context, "discover_mode", "") or "").strip()
        scope = str(getattr(context, "scope", "") or "").strip()
        if not discover_mode:
            _, discover_mode, default_scope = resolve_discover_cursor_inputs(job)
            scope = scope or default_scope
        snapshot["discover_mode"] = discover_mode
        if scope:
            snapshot["scope"] = scope
    else:
        _, discover_mode, scope = resolve_discover_cursor_inputs(job)
        snapshot["discover_mode"] = discover_mode
        if scope:
            snapshot["scope"] = scope

    candidates = getattr(state, "candidates", None) if state is not None else None
    if candidates:
        from crawler.pipeline import job_finalize_flow

        last_tid = job_finalize_flow.max_candidate_tid(candidates)
        if last_tid > 0:
            snapshot["last_tid"] = last_tid

    return snapshot
