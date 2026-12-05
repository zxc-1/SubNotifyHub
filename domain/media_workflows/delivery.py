"""Events and request receipts for media delivery side effects."""

from dataclasses import dataclass

from ._validation import require_ids

_REFRESH_STATES = frozenset({"requested", "failed", "unknown"})


@dataclass(frozen=True, slots=True)
class DeliveryEvent:
    event_id: str
    source_event_id: int
    kind: str
    owner_key: str
    job_id: str | None
    subscription_id: str | None
    payload: dict

    def __post_init__(self) -> None:
        require_ids(event_id=self.event_id, owner_key=self.owner_key)


@dataclass(frozen=True, slots=True)
class RefreshReceipt:
    state: str
    code: str | None
    retryable: bool

    def __post_init__(self) -> None:
        if self.state not in _REFRESH_STATES:
            raise ValueError("invalid refresh state")
