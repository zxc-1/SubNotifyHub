"""Job commands, receipts and execution leases."""

from dataclasses import dataclass

from ._validation import require_ids
from .context import CommandContext
from .states import JOB_STATES


@dataclass(frozen=True, slots=True)
class JobCommand:
    kind: str
    subject_ref: str
    dedupe_key: str
    payload: dict
    config_revision: int
    owner_key: str
    context: CommandContext
    priority: int = 50
    parent_job_id: str | None = None

    def __post_init__(self) -> None:
        require_ids(kind=self.kind, subject_ref=self.subject_ref, dedupe_key=self.dedupe_key, owner_key=self.owner_key)
        if self.parent_job_id is not None:
            require_ids(parent_job_id=self.parent_job_id)
        if type(self.priority) is not int or not 0 <= self.priority <= 100:
            raise ValueError("priority must be an integer between 0 and 100")


@dataclass(frozen=True, slots=True)
class JobReceipt:
    job_id: str
    state: str
    attempt_no: int
    revision: int
    created: bool

    def __post_init__(self) -> None:
        require_ids(job_id=self.job_id)
        if self.state not in JOB_STATES:
            raise ValueError("invalid Job state")


@dataclass(frozen=True, slots=True)
class JobClaim:
    job_id: str
    attempt_no: int
    lease_epoch: int
    lease_owner: str
    lease_until_ms: int

    def __post_init__(self) -> None:
        require_ids(job_id=self.job_id, lease_owner=self.lease_owner)
