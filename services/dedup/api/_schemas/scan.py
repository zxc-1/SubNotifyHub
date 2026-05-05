# -*- coding: utf-8 -*-
"""Scan module response schemas: start / status / cancel / pause / resume.

跳过的 endpoint:
- GET /scan/{task_id}/sse: StreamingResponse, 不走 response_model。

``GET /scan/active`` 用 discriminated union 覆盖两种分支 shape (见
``ScanActiveData`` 与 ``GetScanActiveResponse``)。
"""

from __future__ import annotations

from typing import Annotated, List, Literal, Optional, Union

from pydantic import Field

from ._envelope import DedupSuccessEnvelope, _StrictData


class ScanStartData(_StrictData):
    """``POST /scan/start`` 的 ``data`` 子结构。"""

    task_id: str
    status: str
    message: str


class ScanActiveNoTaskData(_StrictData):
    """``GET /scan/active`` 无活跃任务时的 ``data`` 子结构。"""

    has_active: Literal[False]


class ScanActiveTaskData(_StrictData):
    """``GET /scan/active`` 有活跃任务时的 ``data`` 子结构。

    handler (scan.py:131-133) 走 ``ScanTaskStatus.to_dict()`` + ``has_active=True``,
    所以这里的字段集合 = ``ScanTaskStatus`` 全字段 + ``has_active``。
    """

    has_active: Literal[True]
    task_id: str
    created_at: Optional[str] = None
    status: str
    progress: float
    scanned_count: int
    total_count: int
    current_path: Optional[str] = None
    duplicate_groups: int
    duplicate_files: int
    reclaimable_size: int
    error_message: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    failed_files: List[str]
    estimated_remaining_seconds: Optional[int] = None
    scan_speed: float


# Pydantic v2 discriminated union: 根据 has_active 字段值自动 dispatch 到对应分支
ScanActiveData = Annotated[
    Union[ScanActiveNoTaskData, ScanActiveTaskData],
    Field(discriminator="has_active"),
]


class GetScanActiveResponse(_StrictData):
    """``GET /scan/active`` 的完整响应 envelope (polymorphic data)。

    与其他 endpoint 用 ``DedupSuccessEnvelope[T]`` 不同, 这里 ``data`` 是
    discriminated union 而不是单个 BaseModel, 所以单独写完整 envelope。
    """

    success: Literal[True] = True
    data: ScanActiveData
    timestamp: str


class ScanStatusData(_StrictData):
    """``GET /scan/{task_id}`` 的 ``data`` 子结构 (12 字段)。"""

    task_id: str
    status: str
    progress: float
    scanned_count: int
    total_count: int
    current_path: Optional[str] = None
    duplicate_groups: int
    duplicate_files: int
    reclaimable_size: int
    error_message: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None


class ScanCancelData(_StrictData):
    """``POST /scan/{task_id}/cancel`` 的 ``data`` 子结构。"""

    task_id: str
    cancelled: bool
    message: str


class ScanPauseData(_StrictData):
    """``POST /scan/{task_id}/pause`` 的 ``data`` 子结构。"""

    task_id: str
    paused: bool
    message: str


class ScanResumeData(_StrictData):
    """``POST /scan/{task_id}/resume`` 的 ``data`` 子结构。"""

    task_id: str
    resumed: bool
    message: str


StartScanResponse = DedupSuccessEnvelope[ScanStartData]
GetScanStatusResponse = DedupSuccessEnvelope[ScanStatusData]
CancelScanResponse = DedupSuccessEnvelope[ScanCancelData]
PauseScanResponse = DedupSuccessEnvelope[ScanPauseData]
ResumeScanResponse = DedupSuccessEnvelope[ScanResumeData]


__all__ = [
    "ScanStartData",
    "ScanActiveNoTaskData",
    "ScanActiveTaskData",
    "ScanActiveData",
    "GetScanActiveResponse",
    "ScanStatusData",
    "ScanCancelData",
    "ScanPauseData",
    "ScanResumeData",
    "StartScanResponse",
    "GetScanStatusResponse",
    "CancelScanResponse",
    "PauseScanResponse",
    "ResumeScanResponse",
]
