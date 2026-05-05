# -*- coding: utf-8 -*-
"""Operations module response schemas: list / detail / undo."""

from __future__ import annotations

from typing import List, Optional

from ._envelope import DedupSuccessEnvelope, _StrictData


class OperationLogItem(_StrictData):
    """``GET /operations`` 列表元素。"""

    op_id: str
    op_type: str
    file_count: int
    total_size: int
    status: str
    can_undo: bool
    created_at: str
    undone_at: Optional[str] = None


class OperationLogsListData(_StrictData):
    """``GET /operations`` 的 ``data`` 子结构。"""

    logs: List[OperationLogItem]
    total_count: int
    page: int
    page_size: int
    total_pages: int


class OperationFileItem(_StrictData):
    """``GET /operations/{op_id}`` 文件子项 (4 字段, 与 ``OperationFile`` dataclass 一致)。

    注: 历史版本 schema 声明过 ``status`` 字段, 但 ``OperationFile`` dataclass
    没有这个字段, handler 访问 ``f.status`` 会 AttributeError。log 级别有
    ``status`` (见 ``OperationDetailData.status``, 粒度是整个 op); 文件级别没有。
    """

    file_id: str
    original_path: str
    target_path: Optional[str] = None
    size: int


class OperationDetailData(_StrictData):
    """``GET /operations/{op_id}`` 的 ``data`` 子结构。"""

    op_id: str
    op_type: str
    file_count: int
    total_size: int
    status: str
    can_undo: bool
    created_at: str
    undone_at: Optional[str] = None
    error_message: Optional[str] = None
    files: List[OperationFileItem]


class OperationUndoData(_StrictData):
    """``POST /operations/{op_id}/undo`` 的 ``data`` 子结构。"""

    op_id: str
    success: bool
    restored_count: int
    failed_count: int
    error_message: Optional[str] = None


GetOperationsResponse = DedupSuccessEnvelope[OperationLogsListData]
GetOperationDetailResponse = DedupSuccessEnvelope[OperationDetailData]
UndoOperationResponse = DedupSuccessEnvelope[OperationUndoData]


__all__ = [
    "OperationLogItem",
    "OperationLogsListData",
    "OperationFileItem",
    "OperationDetailData",
    "OperationUndoData",
    "GetOperationsResponse",
    "GetOperationDetailResponse",
    "UndoOperationResponse",
]
