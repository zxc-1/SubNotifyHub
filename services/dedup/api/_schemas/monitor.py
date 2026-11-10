# -*- coding: utf-8 -*-
"""Monitor module response schemas.

覆盖 10 个 endpoint:

- ``GET /monitor/config`` / ``PUT /monitor/config``
- ``GET /monitor/logs``
- ``GET /monitor/logs/pending``
- ``GET /monitor/logs/{log_id}``
- ``POST /monitor/logs/{log_id}/merge``
- ``POST /monitor/logs/{log_id}/keep_new``
- ``POST /monitor/logs/{log_id}/keep_old``
- ``POST /monitor/logs/{log_id}/ignore``
- ``POST /monitor/logs/batch``
"""

from __future__ import annotations

from typing import List, Literal, Optional

from ._envelope import DedupSuccessEnvelope, _StrictData


class MonitorConfigData(_StrictData):
    """``GET /monitor/config`` 的 ``data`` 子结构。"""

    enabled: bool
    strategy: str
    score_threshold: float


class MonitorConfigUpdateData(MonitorConfigData):
    """``PUT /monitor/config`` 的 ``data`` 子结构 (额外带 message)。"""

    message: str


class MonitorLogItem(_StrictData):
    """``/monitor/logs`` ``data.logs[]`` 列表元素。

    ``media_lookup_id``：POST /groups/media 的反查键（剧集取剧目录的 tmdbid 标签，补 ``|tv``），无法反查为 null。
    ``decided_by``：auto = 策略自动处理，manual = 页面上手动处理，null = 还没处理（待确认 / 仅通知）。
    """

    log_id: str
    timestamp: str
    file_path: str
    file_name: str
    media_id: Optional[str] = None
    duplicate_of: Optional[str] = None
    new_score: Optional[float] = None
    existing_score: Optional[float] = None
    action_taken: Optional[str] = None
    result: str
    media_lookup_id: Optional[str] = None
    decided_by: Optional[Literal["auto", "manual"]] = None


class MonitorLogsData(_StrictData):
    """``GET /monitor/logs`` 的 ``data`` 子结构。"""

    logs: List[MonitorLogItem]
    total_count: int


class MonitorLogPendingItem(_StrictData):
    """``GET /monitor/logs/pending`` ``items[]`` 元素 (11 字段, 含 ``log_id``, 不含 ``action_taken``)。"""

    log_id: str
    timestamp: str
    file_path: str
    file_name: str
    media_id: Optional[str] = None
    duplicate_of: Optional[str] = None
    new_score: Optional[float] = None
    existing_score: Optional[float] = None
    result: str
    media_lookup_id: Optional[str] = None
    decided_by: Optional[Literal["auto", "manual"]] = None


class MonitorLogsPendingData(_StrictData):
    """``GET /monitor/logs/pending`` 的 ``data`` 子结构。"""

    items: List[MonitorLogPendingItem]
    total_count: int


class MonitorLogDetailData(_StrictData):
    """``GET /monitor/logs/{log_id}`` 的 ``data`` 子结构 (12 字段, 含 ``log_id`` + ``action_taken``)。"""

    log_id: str
    timestamp: str
    file_path: str
    file_name: str
    media_id: Optional[str] = None
    duplicate_of: Optional[str] = None
    new_score: Optional[float] = None
    existing_score: Optional[float] = None
    action_taken: Optional[str] = None
    result: str
    media_lookup_id: Optional[str] = None
    decided_by: Optional[Literal["auto", "manual"]] = None


class MonitorLogActionData(_StrictData):
    """``POST /monitor/logs/{log_id}/{merge,keep_new,keep_old,ignore}`` 的 ``data`` 子结构。

    ``affected_files`` 在 ``merge`` / ``keep_new`` / ``keep_old`` 三个 handler 里有值,
    ``ignore`` handler 不返回该 key; 用 Optional 承接即可 (``extra="forbid"`` 不会
    干扰 Optional 的 missing 语义)。
    """

    log_id: str
    action: str
    message: str
    old_status: Optional[str] = None
    new_status: Optional[str] = None
    affected_files: Optional[List[str]] = None


class MonitorLogBatchResultItem(_StrictData):
    """``POST /monitor/logs/batch`` ``results[]`` 元素 (6 字段)。"""

    log_id: str
    success: bool
    action: str
    message: str
    old_status: Optional[str] = None
    new_status: Optional[str] = None


class MonitorLogBatchData(_StrictData):
    """``POST /monitor/logs/batch`` 的 ``data`` 子结构。"""

    success_count: int
    failed_count: int
    results: List[MonitorLogBatchResultItem]


GetMonitorConfigResponse = DedupSuccessEnvelope[MonitorConfigData]
UpdateMonitorConfigResponse = DedupSuccessEnvelope[MonitorConfigUpdateData]
GetMonitorLogsResponse = DedupSuccessEnvelope[MonitorLogsData]
GetMonitorLogsPendingResponse = DedupSuccessEnvelope[MonitorLogsPendingData]
GetMonitorLogDetailResponse = DedupSuccessEnvelope[MonitorLogDetailData]
MonitorLogActionResponse = DedupSuccessEnvelope[MonitorLogActionData]
MonitorLogBatchResponse = DedupSuccessEnvelope[MonitorLogBatchData]


__all__ = [
    "MonitorConfigData",
    "MonitorConfigUpdateData",
    "MonitorLogItem",
    "MonitorLogsData",
    "MonitorLogPendingItem",
    "MonitorLogsPendingData",
    "MonitorLogDetailData",
    "MonitorLogActionData",
    "MonitorLogBatchResultItem",
    "MonitorLogBatchData",
    "GetMonitorConfigResponse",
    "UpdateMonitorConfigResponse",
    "GetMonitorLogsResponse",
    "GetMonitorLogsPendingResponse",
    "GetMonitorLogDetailResponse",
    "MonitorLogActionResponse",
    "MonitorLogBatchResponse",
]
