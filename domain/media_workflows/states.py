"""State transitions permitted by the native media job lifecycle."""

TERMINAL_JOB_STATES = frozenset({"succeeded", "partial_success", "failed", "cancelled"})
CONTROL_JOB_STATES = frozenset({"waiting_external", "reconciling", "cancel_requested"})

_JOB_TRANSITIONS = {
    "queued": frozenset({"running", "cancelled"}),
    "running": TERMINAL_JOB_STATES | {"queued", "waiting_retry", "waiting_external", "waiting_review", "reconciling", "cancel_requested"},
    "waiting_retry": frozenset({"queued", "cancelled"}),
    "waiting_external": frozenset({"queued", "waiting_external", "waiting_review", "reconciling", "cancel_requested"}),
    "waiting_review": frozenset({"queued", "reconciling", "cancel_requested", "cancelled", "succeeded", "failed"}),
    "reconciling": TERMINAL_JOB_STATES | {"queued", "waiting_review", "reconciling", "cancel_requested"},
    "cancel_requested": frozenset({"cancel_requested", "cancelled", "reconciling", "waiting_review"}),
    "succeeded": frozenset(),
    "partial_success": frozenset({"queued"}),
    "failed": frozenset({"queued"}),
    "cancelled": frozenset(),
}
JOB_STATES = frozenset(_JOB_TRANSITIONS)
_CANCELLATION_TARGETS = frozenset({"cancel_requested", "reconciling", "waiting_review", "cancelled"})


def can_transition_job(current_state: str, next_state: str, *, cancellation_requested: bool = False) -> bool:
    """Check the state edge. The caller must also verify its lease, revision and receipts."""
    allowed = _JOB_TRANSITIONS.get(current_state)
    return allowed is not None and next_state in allowed and (not cancellation_requested or next_state in _CANCELLATION_TARGETS)
