# -*- coding: utf-8 -*-
"""Clean module response schemas: clean / preview / execute / export."""

from __future__ import annotations

from typing import List, Optional

from ._envelope import DedupSuccessEnvelope, _StrictData


class CleanFailedFileItem(_StrictData):
    """``failed_files[]`` 元素 (file_id + error)。"""

    file_id: str
    error: str


class CleanResultData(_StrictData):
    """``POST /clean`` / ``/clean/preview`` / ``/clean/execute`` 的 ``data`` 子结构。"""

    success_count: int
    failed_count: int
    skipped_count: int
    released_size: int
    failed_files: List[CleanFailedFileItem]
    dry_run: bool


CleanResponse = DedupSuccessEnvelope[CleanResultData]


# ============================================================================
# /export (JSON) — shape 由 cleaner.export_duplicates 固定, include_recommended 只过滤 files, 不加字段
# ============================================================================


class ExportFileItem(_StrictData):
    """``groups[].files[]`` 元素, 由 ``cleaner.export_duplicates`` 固定生成 11 字段。"""

    file_id: str
    path: str
    name: str
    size: int
    sha1: Optional[str] = None
    resolution: Optional[str] = None
    codec: Optional[str] = None
    source: Optional[str] = None
    quality_score: float
    is_recommended: bool
    is_adult: bool


class ExportGroupItem(_StrictData):
    """``groups[]`` 元素 (10 字段 + files 嵌套)。"""

    group_id: str
    media_title: str
    media_id: Optional[str] = None
    media_type: str
    match_type: str
    is_exact_duplicate: bool
    file_count: int
    total_size: int
    reclaimable_size: int
    recommended_file_id: Optional[str] = None
    files: List[ExportFileItem]


class ExportDuplicatesData(_StrictData):
    """``GET /export`` ``data`` 顶层 5 键 (cleaner.export_duplicates 固定输出)。"""

    export_time: str
    total_groups: int
    total_files: int
    total_reclaimable_size: int
    groups: List[ExportGroupItem]


ExportDuplicatesResponse = DedupSuccessEnvelope[ExportDuplicatesData]


__all__ = [
    "CleanFailedFileItem",
    "CleanResultData",
    "CleanResponse",
    "ExportFileItem",
    "ExportGroupItem",
    "ExportDuplicatesData",
    "ExportDuplicatesResponse",
]
