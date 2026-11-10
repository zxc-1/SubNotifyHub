from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable


@dataclass(slots=True)
class ImportIssue:
    code: str
    message: str
    row_number: int | None = None
    details: dict[str, object] = field(default_factory=dict)


class ImportValidationError(ValueError):
    def __init__(self, code: str, message: str, *, row_number: int | None = None, details: dict[str, object] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.row_number = row_number
        self.details = dict(details or {})


@dataclass(frozen=True, slots=True)
class LegacyNsfwRow:
    row_number: int
    original_filename: str
    tid: int | None = None
    number: str | None = None
    title: str | None = None
    publish_date: str | None = None
    magnet: str | None = None
    preview_images: str | None = None
    detail_url: str | None = None
    size: int | None = None
    section: str | None = None
    category: str | None = None
    website: str | None = None
    create_time: str | None = None
    update_time: str | None = None
    sub_type: str | None = None
    emby: int | None = None
    extra: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class LegacyReadResult:
    rows: Iterable[LegacyNsfwRow]
    warnings: list[ImportIssue] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class NormalizedLegacyRow:
    row_number: int
    source: str
    tid: int | None
    number: str | None
    title: str | None
    publish_date: str | None
    magnet: str | None
    preview_images: list[str]
    detail_url: str | None
    size: int | None
    section: str | None
    category: str | None
    create_time: str | None
    update_time: str | None
    sub_type: str | None
    emby: int | None
    extra: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ImportIdentity:
    identity_canonical_detail_url: str | None
    stored_detail_url: str | None
    source_tid_candidates: list[int]
    magnet_hash: str | None


@dataclass(slots=True)
class ImportPreview:
    import_id: str
    file_name: str = ""
    file_type: str = ""
    file_size: int = 0
    file_sha256: str = ""
    expires_at: str | None = None
    source_rows: int = 0
    valid_rows: int = 0
    total_rows: int = 0
    insert_rows: int = 0
    update_rows: int = 0
    skip_rows: int = 0
    stale_rows: int = 0
    # 文章已在库里、但缺 article_flags 行的数目：写入会补上，所以新增 / 更新都是 0 时也不是「没有要写的」
    flags_missing_rows: int = 0
    invalid_rows: int = 0
    conflict_rows: int = 0
    duplicate_identity_rows: int = 0
    duplicate_source_magnet_groups: int = 0
    current_article_rows: int = 0
    sources: dict[str, int] = field(default_factory=dict)
    blocked: bool = False
    errors: list[ImportIssue] = field(default_factory=list)
    warnings: list[ImportIssue] = field(default_factory=list)
    truncated_errors: bool = False
