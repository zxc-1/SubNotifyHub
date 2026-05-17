from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from crawler.models.types import CrawlJob
from crawler.pipeline.job_cursor_state import DiscoverCursorState

if TYPE_CHECKING:
    from crawler.pipeline.run_job import DiscoverJobContext, DiscoverJobState


@dataclass(slots=True)
class DiscoverJobStageTrace:
    stage_names: list[str] = field(default_factory=list)
    failed_stage: str | None = None
    rollback_reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "stage_names": list(self.stage_names),
            "failed_stage": self.failed_stage,
            "rollback_reason": self.rollback_reason,
        }


@dataclass(slots=True)
class DiscoverJobRuntime:
    trace: DiscoverJobStageTrace = field(default_factory=DiscoverJobStageTrace)
    cursor_state: DiscoverCursorState = field(default_factory=DiscoverCursorState)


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


def create_discover_runtime() -> DiscoverJobRuntime:
    return DiscoverJobRuntime()


def _current_discover_stage(runtime: DiscoverJobRuntime) -> str:
    return runtime.trace.stage_names[-1] if runtime.trace.stage_names else "prepare"


def _capture_discover_cursor(
    runtime: DiscoverJobRuntime,
    job: CrawlJob,
    *,
    stage: str,
    context: DiscoverJobContext | None = None,
    state: DiscoverJobState | None = None,
) -> None:
    runtime.cursor_state.capture(job, stage=stage, context=context, state=state)


def mark_discover_stage(
    runtime: DiscoverJobRuntime,
    job: CrawlJob,
    *,
    stage: str,
    context: DiscoverJobContext | None = None,
    state: DiscoverJobState | None = None,
) -> None:
    runtime.trace.stage_names.append(stage)
    _capture_discover_cursor(runtime, job, stage=stage, context=context, state=state)


def refresh_discover_cursor(
    runtime: DiscoverJobRuntime,
    job: CrawlJob,
    *,
    context: DiscoverJobContext | None = None,
    state: DiscoverJobState | None = None,
) -> None:
    _capture_discover_cursor(
        runtime,
        job,
        stage=_current_discover_stage(runtime),
        context=context,
        state=state,
    )


def augment_discover_result(result: dict[str, Any], runtime: DiscoverJobRuntime) -> dict[str, Any]:
    output = dict(result)
    output["stage_trace"] = runtime.trace.as_dict()
    output["cursor_snapshot"] = runtime.cursor_state.as_dict()
    return output


def attach_discover_failure(
    exc: Exception,
    runtime: DiscoverJobRuntime,
    job: CrawlJob | None = None,
    *,
    context: DiscoverJobContext | None = None,
    state: DiscoverJobState | None = None,
) -> None:
    failed_stage = _current_discover_stage(runtime)
    runtime.trace.failed_stage = failed_stage
    runtime.trace.rollback_reason = f"{failed_stage}_failed"
    if job is not None:
        _capture_discover_cursor(runtime, job, stage=failed_stage, context=context, state=state)

    rollback_reason = runtime.trace.rollback_reason or "discover_failed"
    exc.error_code = rollback_reason
    exc.rollback_reason = rollback_reason
    exc.stage_trace = runtime.trace.as_dict()
    exc.cursor_snapshot = runtime.cursor_state.as_dict()

    warning_groups: list[list[dict[str, str]]] = []
    if context is not None:
        warning_groups.append(list(getattr(context, "observability_warnings", []) or []))
    if state is not None:
        warning_groups.append(list(getattr(state, "observability_warnings", []) or []))
    merged_warnings: list[dict[str, str]] = []
    for group in warning_groups:
        for item in group:
            if isinstance(item, dict):
                merged_warnings.append({str(key): str(value) for key, value in item.items() if str(key)})
    _annotate_exception_with_observability_warnings(exc, merged_warnings)
