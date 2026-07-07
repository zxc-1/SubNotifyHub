from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from services.crawler.import_models import ImportIssue

ImportJobStatus = Literal["queued", "running", "succeeded", "failed"]
ImportJobPhase = Literal["reading", "backup", "committing", "done", "failed"] | None


@dataclass(slots=True)
class ImportApplyResult:
    applied: bool
    import_id: str
    source_rows: int = 0
    insert_rows: int = 0
    update_rows: int = 0
    skip_rows: int = 0
    stale_rows: int = 0
    conflict_rows: int = 0
    invalid_rows: int = 0
    duplicate_identity_rows: int = 0
    backup_id: str = ""
    backup_name: str = ""
    sources: dict[str, int] = field(default_factory=dict)
    warnings: list[ImportIssue] = field(default_factory=list)


@dataclass(slots=True)
class ImportJob:
    job_id: str
    import_id: str
    status: ImportJobStatus
    phase: ImportJobPhase
    progress_rows: int
    total_rows: int | None
    started_at: str | None
    finished_at: str | None
    result: ImportApplyResult | None = None
    error: ImportIssue | None = None
