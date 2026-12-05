"""Conservative control outcomes when no provider-specific verifier is available."""

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.jobs.registry import JobExecution, JobOutcome

_READ_JOBS = {"library.scan", "library.analyze", "share.analyze", "subscription.search", "plan.build", "strm.cleanup_preview", "legacy.preview"}


def read_error_outcome(execution: JobExecution, error: MediaWorkflowError, result: dict | None = None) -> JobOutcome:
    config = execution.job["config_snapshot"]
    attempt = execution.claim.attempt_no
    if not error.retryable or execution.job["kind"] not in _READ_JOBS or attempt >= config.get("retry_max_attempts", 3):
        return JobOutcome("failed", result=result, code=error.code, message=error.message)
    delays = config.get("retry_delays_seconds", [10, 30, 120])
    now = execution.store.clock()
    wait_ms = 1000 * delays[min(attempt - 1, len(delays) - 1)] if delays else 0
    retry_at = (error.details or {}).get("retry_at_ms")
    earliest = max(now + wait_ms, retry_at if type(retry_at) is int else 0)
    return JobOutcome("waiting_retry", result=result, available_at_ms=earliest, code=error.code, message=error.message, new_attempt=True)


async def control_outcome(execution: JobExecution) -> JobOutcome:
    if execution.job["state"] == "cancel_requested":
        if await execution.store.has_unresolved(execution.claim):
            return JobOutcome("reconciling", code="OPERATION_OUTCOME_UNKNOWN")
        return JobOutcome("cancelled")
    return JobOutcome("waiting_review", code="OPERATION_OUTCOME_UNKNOWN")
