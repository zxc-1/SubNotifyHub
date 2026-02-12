from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable


Handler = Callable[[Any], Awaitable[None]]


@dataclass
class TaskEnvelope:
    """Queue envelope to preserve log context across async boundaries."""

    payload: Any
    trace_id: str = ""
    kind: str = ""
    attempts: int = 0
    created_at: float = 0.0  # time.monotonic() when enqueue() was called
    enqueued_at: float = 0.0  # time.monotonic() when put() actually succeeded
    dedup_key: str = ""  # for debugging/replay
    media_sig: str = ""  # canonical media identity signature (best-effort)
    event: str = ""  # normalized event name (best-effort)
