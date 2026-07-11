from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from services.crawler.import_models import ImportIssue

if TYPE_CHECKING:
    from services.crawler.import_models import ImportPreview

ImportJobStatus = Literal["queued", "running", "succeeded", "failed"]
ImportJobPhase = Literal["reading", "analyzing", "backup", "committing", "done", "failed"] | None
# preview job 跑分类统计（只读）；apply job 跑写入。二者共用同一 ImportJob 与轮询端点，
# 靠 kind 区分终态载荷：preview -> job.preview，apply -> job.result。
ImportJobKind = Literal["preview", "apply"]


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
    kind: ImportJobKind = "apply"
    result: ImportApplyResult | None = None
    # preview-kind job 成功时的分类统计终态；apply-kind job 恒为 None。
    preview: "ImportPreview | None" = None
    error: ImportIssue | None = None
