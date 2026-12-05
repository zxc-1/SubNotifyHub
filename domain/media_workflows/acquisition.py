"""Separate contracts for a single share file and multi-file cloud downloads."""

import base64
import re
from dataclasses import dataclass, field
from typing import TypedDict

from ._validation import require_ids
from .errors import MediaWorkflowError
from .library import CloudEntry, MediaEvidence
from .search import ResourceProvenance, SearchQuery

_ACQUISITION_STATES = frozenset({"accepted", "running", "verified", "unknown", "failed", "cancelled"})
_BTIH_SEPARATORS = re.compile(r"[\s+]+")
_BTIH_HEX = re.compile(r"[0-9a-fA-F]{40}")
_BTIH_BASE32 = re.compile(r"[A-Za-z2-7]{32}")


def normalize_infohash(infohash: str) -> str:
    """Lowercase hex BTIH from a 40-hex or 32-base32 value; whitespace and '+' left by copying are ignored."""
    value = _BTIH_SEPARATORS.sub("", infohash or "")
    if _BTIH_HEX.fullmatch(value):
        return value.lower()
    if _BTIH_BASE32.fullmatch(value):
        return base64.b32decode(value.upper()).hex()
    raise MediaWorkflowError("MAGNET_UNSUPPORTED", "115 离线任务需要可核验的 BTIH 磁力")


@dataclass(frozen=True, slots=True)
class SourceCandidate:
    candidate_id: str
    provider_id: str
    source_ref: dict
    secret_ref: str | None
    evidence: MediaEvidence
    expected_size: int | None
    expected_sha1: str | None
    provenance: tuple[ResourceProvenance, ...]

    def __post_init__(self) -> None:
        require_ids(candidate_id=self.candidate_id, provider_id=self.provider_id)


@dataclass(frozen=True, slots=True)
class ExpandedShare:
    candidates: tuple[SourceCandidate, ...]
    complete: bool
    next_cursor: str | None
    error_code: str | None


@dataclass(frozen=True, slots=True)
class TransferRequest:
    operation_key: str
    candidate: SourceCandidate
    target_binding_id: str
    target_parent_id: str
    owner_key: str

    def __post_init__(self) -> None:
        require_ids(
            operation_key=self.operation_key,
            target_binding_id=self.target_binding_id,
            target_parent_id=self.target_parent_id,
            owner_key=self.owner_key,
        )


@dataclass(frozen=True, slots=True)
class TransferReceipt:
    operation_key: str
    state: str
    external_task_id: str | None
    target: CloudEntry | None
    error_code: str | None

    def __post_init__(self) -> None:
        require_ids(operation_key=self.operation_key)
        if self.state not in _ACQUISITION_STATES:
            raise ValueError("invalid transfer state")
        if self.state == "verified" and (self.target is None or self.target.is_dir):
            raise ValueError("verified transfer requires a target file")


class FileFingerprint(TypedDict):
    size: int
    sha1: str


@dataclass(frozen=True, slots=True)
class MagnetCandidate:
    candidate_id: str
    infohash: str
    magnet_secret_ref: str
    evidence: MediaEvidence
    provenance: tuple[ResourceProvenance, ...]
    pack_season: int | None = None
    expected_file: FileFingerprint | None = None

    def __post_init__(self) -> None:
        require_ids(candidate_id=self.candidate_id, infohash=self.infohash, magnet_secret_ref=self.magnet_secret_ref)


@dataclass(frozen=True, slots=True)
class CloudDownloadRequest:
    operation_key: str
    candidate: MagnetCandidate
    target_binding_id: str
    staging_parent_id: str
    owner_key: str
    query: SearchQuery | None = None

    def __post_init__(self) -> None:
        require_ids(
            operation_key=self.operation_key,
            target_binding_id=self.target_binding_id,
            staging_parent_id=self.staging_parent_id,
            owner_key=self.owner_key,
        )


@dataclass(frozen=True, slots=True)
class CloudDownloadReceipt:
    operation_key: str
    state: str
    remote_state: str
    infohash: str
    external_task_id: str | None
    targets: tuple[CloudEntry, ...]
    output_complete: bool
    error_code: str | None
    parent_names_by_file: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        require_ids(operation_key=self.operation_key, infohash=self.infohash)
        if self.state not in _ACQUISITION_STATES:
            raise ValueError("invalid cloud download state")
        if self.state == "verified" and (not self.output_complete or not self.targets or any(entry.is_dir for entry in self.targets)):
            raise ValueError("verified cloud download requires complete output with verified files")
