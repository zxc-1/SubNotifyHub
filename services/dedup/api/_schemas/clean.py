# -*- coding: utf-8 -*-
"""Clean module response schemas: clean / preview / execute / export."""

from __future__ import annotations

from typing import List, Literal, Optional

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
# Provenance-aware clean plan / execution ledger
# ============================================================================


class CleanRequestData(_StrictData):
    """冻结在 clean plan 中的请求参数。"""

    file_ids: List[str]
    action: str
    target_dir: Optional[str]
    local_action: str
    task_id: Optional[str]


class FileFingerprintData(_StrictData):
    """preview 时冻结的本地文件指纹。

    ``sha256`` 允许为 ``None``，但 ``FileFingerprint.to_dict()`` 总会带这个
    key；因此这里是可空但必填，避免 response_model 静默补默认值。
    """

    device: int
    inode: int
    size: int
    mtime_ns: int
    sha256: Optional[str]


class MediaProvenanceData(_StrictData):
    """STRM/115/Emby 来源与 ownership 事实。"""

    data_source: Literal["115", "emby", "local", "unknown"]
    strm_path: Optional[str]
    playback_identity: Optional[str]
    cloud115_file_id: Optional[str]
    cloud115_parent_cid: Optional[int]
    emby_item_id: Optional[str]
    ownership: Literal["owned", "shared_reference", "unresolved", "not_applicable"]
    verified_account_identity: Optional[str]


class CleanPlanItemData(_StrictData):
    """单个计划项；严格匹配 ``CleanPlanItem.to_dict()``。"""

    file_id: str
    provenance: MediaProvenanceData
    remote_action: Literal["move", "trash", "blocked", "none"]
    local_action: Literal["quarantine", "blocked", "none"]
    allowed: bool
    warnings: List[str]
    original_path: Optional[str]
    quarantine_path: Optional[str]
    source_fingerprint: Optional[FileFingerprintData]
    size_bytes: int
    status: Literal["planned", "blocked"]


class CleanPlanSummaryData(_StrictData):
    total_items: int
    executable_items: int
    blocked_items: int
    remote_items: int
    local_items: int
    total_bytes: int


class CleanPlanData(_StrictData):
    """``POST /clean/preview`` 及单文件 clean 返回的冻结计划。"""

    plan_id: str
    task_id: Optional[str]
    request: CleanRequestData
    items: List[CleanPlanItemData]
    summary: CleanPlanSummaryData
    status: Literal["planned", "running", "completed", "partial", "remote_failed", "local_failed", "remote_unknown", "expired"]
    created_at: str
    expires_at: str


class CleanExecutionItemData(_StrictData):
    """执行账本中单个文件的 remote/local phase 状态。"""

    file_id: str
    remote_state: Literal["none", "blocked", "pending", "running", "succeeded", "failed", "unknown"]
    local_state: Literal["none", "blocked", "pending", "running", "succeeded", "failed", "unknown"]
    remote_error_code: str
    local_error_code: str
    original_path: Optional[str]
    quarantine_path: Optional[str]


class CleanExecutionData(_StrictData):
    """``POST /clean/execute`` 返回的可重试执行账本。"""

    plan_id: str
    status: Literal["planned", "running", "completed", "partial", "remote_failed", "local_failed", "remote_unknown", "expired"]
    items: List[CleanExecutionItemData]
    success_count: int
    failed_count: int


CleanPreviewResponse = DedupSuccessEnvelope[CleanPlanData]
CleanExecuteResponse = DedupSuccessEnvelope[CleanExecutionData]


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
    "CleanRequestData",
    "FileFingerprintData",
    "MediaProvenanceData",
    "CleanPlanItemData",
    "CleanPlanSummaryData",
    "CleanPlanData",
    "CleanExecutionItemData",
    "CleanExecutionData",
    "CleanPreviewResponse",
    "CleanExecuteResponse",
    "ExportFileItem",
    "ExportGroupItem",
    "ExportDuplicatesData",
    "ExportDuplicatesResponse",
]
