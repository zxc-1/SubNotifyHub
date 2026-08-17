"""Immutable clean plan and execution ledger models."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

from .provenance import MediaProvenance

RemoteAction = Literal["move", "trash", "blocked", "none"]
LocalAction = Literal["quarantine", "blocked", "none"]
PlanItemStatus = Literal["planned", "blocked"]
PlanStatus = Literal["planned", "running", "completed", "partial", "remote_failed", "local_failed", "remote_unknown", "expired"]
PhaseName = Literal["remote", "local"]
PhaseState = Literal["none", "blocked", "pending", "running", "succeeded", "failed", "unknown"]


@dataclass(frozen=True, slots=True)
class CleanRequest:
    file_ids: tuple[str, ...]
    action: str
    target_dir: str | None = None
    local_action: str = "none"
    task_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_ids": list(self.file_ids),
            "action": self.action,
            "target_dir": self.target_dir,
            "local_action": self.local_action,
            "task_id": self.task_id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CleanRequest":
        return cls(
            file_ids=tuple(str(item) for item in data.get("file_ids", ())),
            action=str(data.get("action") or ""),
            target_dir=data.get("target_dir"),
            local_action=str(data.get("local_action") or "none"),
            task_id=data.get("task_id"),
        )


@dataclass(frozen=True, slots=True)
class FileFingerprint:
    device: int
    inode: int
    size: int
    mtime_ns: int
    sha256: str | None = None

    def to_dict(self) -> dict[str, int | str | None]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "FileFingerprint | None":
        if data is None:
            return None
        sha256 = data.get("sha256")
        return cls(
            device=int(data.get("device") or 0),
            inode=int(data.get("inode") or 0),
            size=int(data.get("size") or 0),
            mtime_ns=int(data.get("mtime_ns") or 0),
            sha256=str(sha256).lower() if sha256 else None,
        )


@dataclass(frozen=True, slots=True)
class CleanPlanItem:
    file_id: str
    provenance: MediaProvenance
    remote_action: RemoteAction
    local_action: LocalAction
    allowed: bool
    warnings: tuple[str, ...]
    original_path: str | None
    quarantine_path: str | None
    source_fingerprint: FileFingerprint | None
    size_bytes: int
    status: PlanItemStatus

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_id": self.file_id,
            "provenance": self.provenance.to_dict(),
            "remote_action": self.remote_action,
            "local_action": self.local_action,
            "allowed": self.allowed,
            "warnings": list(self.warnings),
            "original_path": self.original_path,
            "quarantine_path": self.quarantine_path,
            "source_fingerprint": self.source_fingerprint.to_dict() if self.source_fingerprint is not None else None,
            "size_bytes": self.size_bytes,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CleanPlanItem":
        provenance = MediaProvenance.from_dict(data.get("provenance"))
        if provenance is None:
            provenance = MediaProvenance("unknown", None, None, None, None, None, "unresolved")
        return cls(
            file_id=str(data.get("file_id") or ""),
            provenance=provenance,
            remote_action=str(data.get("remote_action") or "none"),  # type: ignore[arg-type]
            local_action=str(data.get("local_action") or "none"),  # type: ignore[arg-type]
            allowed=bool(data.get("allowed")),
            warnings=tuple(str(item) for item in data.get("warnings", ())),
            original_path=data.get("original_path"),
            quarantine_path=data.get("quarantine_path"),
            source_fingerprint=FileFingerprint.from_dict(data.get("source_fingerprint")),
            size_bytes=int(data.get("size_bytes") or 0),
            status=str(data.get("status") or "blocked"),  # type: ignore[arg-type]
        )


@dataclass(frozen=True, slots=True)
class CleanPlanSummary:
    total_items: int
    executable_items: int
    blocked_items: int
    remote_items: int
    local_items: int
    total_bytes: int

    @classmethod
    def from_items(cls, items: Sequence[CleanPlanItem]) -> "CleanPlanSummary":
        rows = tuple(items)
        return cls(
            total_items=len(rows),
            executable_items=sum(item.allowed for item in rows),
            blocked_items=sum(not item.allowed for item in rows),
            remote_items=sum(item.remote_action in {"move", "trash"} for item in rows),
            local_items=sum(item.local_action == "quarantine" for item in rows),
            total_bytes=sum(item.size_bytes for item in rows if item.allowed),
        )

    def to_dict(self) -> dict[str, int]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CleanPlanSummary":
        return cls(
            total_items=int(data.get("total_items") or 0),
            executable_items=int(data.get("executable_items") or 0),
            blocked_items=int(data.get("blocked_items") or 0),
            remote_items=int(data.get("remote_items") or 0),
            local_items=int(data.get("local_items") or 0),
            total_bytes=int(data.get("total_bytes") or 0),
        )


@dataclass(frozen=True, slots=True)
class CleanPlan:
    plan_id: str
    task_id: str | None
    request: CleanRequest
    items: tuple[CleanPlanItem, ...]
    summary: CleanPlanSummary
    status: PlanStatus
    created_at: str
    expires_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "task_id": self.task_id,
            "request": self.request.to_dict(),
            "items": [item.to_dict() for item in self.items],
            "summary": self.summary.to_dict(),
            "status": self.status,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CleanPlan":
        return cls(
            plan_id=str(data.get("plan_id") or ""),
            task_id=data.get("task_id"),
            request=CleanRequest.from_dict(data.get("request", {})),
            items=tuple(CleanPlanItem.from_dict(item) for item in data.get("items", ())),
            summary=CleanPlanSummary.from_dict(data.get("summary", {})),
            status=str(data.get("status") or "planned"),  # type: ignore[arg-type]
            created_at=str(data.get("created_at") or ""),
            expires_at=str(data.get("expires_at") or ""),
        )


@dataclass(frozen=True, slots=True)
class CleanExecutionItem:
    file_id: str
    remote_state: PhaseState
    local_state: PhaseState
    remote_error_code: str
    local_error_code: str
    original_path: str | None
    quarantine_path: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CleanExecutionItem":
        return cls(
            file_id=str(data.get("file_id") or ""),
            remote_state=str(data.get("remote_state") or "none"),  # type: ignore[arg-type]
            local_state=str(data.get("local_state") or "none"),  # type: ignore[arg-type]
            remote_error_code=str(data.get("remote_error_code") or ""),
            local_error_code=str(data.get("local_error_code") or ""),
            original_path=data.get("original_path"),
            quarantine_path=data.get("quarantine_path"),
        )


@dataclass(frozen=True, slots=True)
class CleanExecutionResult:
    plan_id: str
    status: str
    items: tuple[CleanExecutionItem, ...]
    success_count: int
    failed_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "status": self.status,
            "items": [item.to_dict() for item in self.items],
            "success_count": self.success_count,
            "failed_count": self.failed_count,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "CleanExecutionResult | None":
        if data is None:
            return None
        return cls(
            plan_id=str(data.get("plan_id") or ""),
            status=str(data.get("status") or ""),
            items=tuple(CleanExecutionItem.from_dict(item) for item in data.get("items", ())),
            success_count=int(data.get("success_count") or 0),
            failed_count=int(data.get("failed_count") or 0),
        )
