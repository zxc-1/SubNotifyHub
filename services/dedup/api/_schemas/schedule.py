# -*- coding: utf-8 -*-
"""Schedule module response schemas: /schedule/config (GET/PUT) + /schedule/status + /schedule/trigger."""

from __future__ import annotations

from typing import Optional

from ._envelope import DedupSuccessEnvelope, _StrictData


class ScheduleConfigData(_StrictData):
    """``GET /schedule/config`` 的 ``data`` 子结构。"""

    enabled: bool
    scan_cron: str
    clean_enabled: bool
    clean_cron: str
    use_incremental: bool


class ScheduleConfigUpdateData(ScheduleConfigData):
    """``PUT /schedule/config`` 的 ``data`` 子结构 (额外带 message)。"""

    message: str


class ScheduleStatusData(_StrictData):
    """``GET /schedule/status`` 的 ``data`` 子结构。

    时间字段持久化时是 ISO str, 未运行时是 ``None``。
    ``current_task_id`` 同样 nullable。
    """

    running: bool
    last_scan_time: Optional[str] = None
    last_clean_time: Optional[str] = None
    next_scan_time: Optional[str] = None
    next_clean_time: Optional[str] = None
    current_task_id: Optional[str] = None


class ScheduleTriggerData(_StrictData):
    """``POST /schedule/trigger`` 的 ``data`` 子结构。"""

    task_type: str
    task_id: str
    message: str


GetScheduleConfigResponse = DedupSuccessEnvelope[ScheduleConfigData]
UpdateScheduleConfigResponse = DedupSuccessEnvelope[ScheduleConfigUpdateData]
GetScheduleStatusResponse = DedupSuccessEnvelope[ScheduleStatusData]
TriggerScheduleResponse = DedupSuccessEnvelope[ScheduleTriggerData]


__all__ = [
    "ScheduleConfigData",
    "ScheduleConfigUpdateData",
    "ScheduleStatusData",
    "ScheduleTriggerData",
    "GetScheduleConfigResponse",
    "UpdateScheduleConfigResponse",
    "GetScheduleStatusResponse",
    "TriggerScheduleResponse",
]
