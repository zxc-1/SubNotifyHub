# -*- coding: utf-8 -*-
"""Notify module response schemas: config GET/PUT."""

from __future__ import annotations

from ._envelope import DedupSuccessEnvelope, _StrictData


class NotifyConfigData(_StrictData):
    """``GET /notify/config`` 的 ``data`` 子结构。"""

    enabled: bool
    on_scan_complete: bool
    on_clean_complete: bool
    on_duplicate_found: bool
    on_error: bool


class NotifyConfigUpdateData(NotifyConfigData):
    """``PUT /notify/config`` 的 ``data`` 子结构 (额外带 message)。"""

    message: str


GetNotifyConfigResponse = DedupSuccessEnvelope[NotifyConfigData]
UpdateNotifyConfigResponse = DedupSuccessEnvelope[NotifyConfigUpdateData]


__all__ = [
    "NotifyConfigData",
    "NotifyConfigUpdateData",
    "GetNotifyConfigResponse",
    "UpdateNotifyConfigResponse",
]
