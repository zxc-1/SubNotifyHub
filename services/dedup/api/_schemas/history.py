# -*- coding: utf-8 -*-
"""History module response schemas: list / load / delete."""

from __future__ import annotations

from typing import List, Optional

from ._envelope import DedupSuccessEnvelope, _StrictData


class ScanOptionsItem(_StrictData):
    """``ScanOptions.to_dict()`` 输出 (7 字段)。"""

    target: str
    video_only: bool
    recursive: bool
    path_filter: Optional[str] = None
    scope_cid: Optional[int] = None
    emby_library: Optional[str] = None
    incremental: bool


class ScanSummaryItem(_StrictData):
    """``ScanSummary.to_dict()`` 输出 (5 字段)。"""

    duplicate_groups: int
    duplicate_files: int
    reclaimable_size: int
    total_scanned: int
    scan_duration_seconds: float


class ScanHistoryGroupItem(_StrictData):
    """``GET /scan/history/{task_id}`` ``data.groups[]`` 元素 (handler 显式 10 字段, history.py:88-101)。

    注: 跟 ``_schemas/groups.GroupSummaryItem`` 不同 — history handler 不返
    ``best_score`` / ``worst_score``。
    """

    group_id: str
    media_title: str
    media_id: Optional[str] = None
    media_type: str
    match_type: str
    file_count: int
    total_size: int
    reclaimable_size: int
    recommended_file_id: str
    is_exact_duplicate: bool


class ScanHistoryItem(_StrictData):
    """``GET /scan/history`` 列表元素。"""

    task_id: str
    scan_time: str
    status: str
    options: ScanOptionsItem
    summary: ScanSummaryItem
    error_message: Optional[str] = None


class ScanHistoryListData(_StrictData):
    """``GET /scan/history`` 的 ``data`` 子结构。"""

    entries: List[ScanHistoryItem]
    total_count: int
    page: int
    page_size: int
    total_pages: int


class ScanHistoryLoadData(_StrictData):
    """``GET /scan/history/{task_id}`` 的 ``data`` 子结构。"""

    task_id: str
    scan_time: str
    status: str
    options: ScanOptionsItem
    summary: ScanSummaryItem
    groups: List[ScanHistoryGroupItem]
    error_message: Optional[str] = None


class ScanHistoryDeletedData(_StrictData):
    """``DELETE /scan/history/{task_id}`` 的 ``data`` 子结构。"""

    task_id: str
    deleted: bool
    message: str


GetScanHistoryResponse = DedupSuccessEnvelope[ScanHistoryListData]
LoadScanHistoryResponse = DedupSuccessEnvelope[ScanHistoryLoadData]
DeleteScanHistoryResponse = DedupSuccessEnvelope[ScanHistoryDeletedData]


__all__ = [
    "ScanOptionsItem",
    "ScanSummaryItem",
    "ScanHistoryGroupItem",
    "ScanHistoryItem",
    "ScanHistoryListData",
    "ScanHistoryLoadData",
    "ScanHistoryDeletedData",
    "GetScanHistoryResponse",
    "LoadScanHistoryResponse",
    "DeleteScanHistoryResponse",
]
