"""Media command attribution."""

from dataclasses import dataclass

from ._validation import require_ids


@dataclass(frozen=True, slots=True)
class CommandContext:
    actor_key: str
    origin: str
    request_id: str
    trace_id: str
    backend_instance_id: str
    parent_trace_id: str | None = None
    parent_span_id: str | None = None

    def __post_init__(self) -> None:
        require_ids(
            actor_key=self.actor_key,
            origin=self.origin,
            request_id=self.request_id,
            trace_id=self.trace_id,
            backend_instance_id=self.backend_instance_id,
        )
        if self.parent_trace_id is not None:
            require_ids(parent_trace_id=self.parent_trace_id)
        if self.parent_span_id is not None:
            require_ids(parent_span_id=self.parent_span_id)
