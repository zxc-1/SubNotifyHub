from __future__ import annotations

from core.exceptions.policy import runtime_policy_log_kwargs
from core.exceptions.runtime_template import attach_runtime_policy_details

WORKER_DELIVERY_ERROR_CODE = "worker.notify.delivery_failed"


def worker_runtime_policy(*, trace_id: str = "") -> dict[str, str]:
    return runtime_policy_log_kwargs(WORKER_DELIVERY_ERROR_CODE, trace_id=trace_id)


def attach_worker_runtime_policy(exc: Exception, *, trace_id: str = "") -> Exception:
    return attach_runtime_policy_details(exc, **worker_runtime_policy(trace_id=trace_id))


def worker_failure_exception(reason: str, *, trace_id: str = "") -> RuntimeError:
    return attach_worker_runtime_policy(RuntimeError(str(reason or "notifier worker failure")), trace_id=trace_id)
