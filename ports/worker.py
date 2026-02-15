"""Worker enqueue result types.

Historically :meth:`notifier.worker.NotificationWorker.enqueue` returned a
boolean, which loses context (duplicate vs queue full vs stopped).

This module defines a small, dependency-free result type so callers can make
better decisions (HTTP status codes, retries, logs).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class EnqueueStatus(str, Enum):
    OK = "ok"
    DUPLICATE = "duplicate"
    QUEUE_FULL = "queue_full"
    STOPPED = "stopped"
    ERROR = "error"


@dataclass(frozen=True)
class EnqueueResult:
    """Result of a worker enqueue attempt."""

    ok: bool
    status: EnqueueStatus
    reason: str = ""
    retry_after: Optional[float] = None

    @staticmethod
    def ok_result(*, status: EnqueueStatus = EnqueueStatus.OK, reason: str = "") -> "EnqueueResult":
        return EnqueueResult(ok=True, status=status, reason=reason)

    @staticmethod
    def fail(
        *,
        status: EnqueueStatus,
        reason: str = "",
        retry_after: Optional[float] = None,
    ) -> "EnqueueResult":
        return EnqueueResult(ok=False, status=status, reason=reason, retry_after=retry_after)
