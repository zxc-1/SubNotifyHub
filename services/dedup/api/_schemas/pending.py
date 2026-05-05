# -*- coding: utf-8 -*-
"""Pending module response schemas: list / approve / reject / batch-approve / batch-reject.

注: pending list ``items[].new_file`` / ``items[].existing_files[]`` 是
``FileInfo.to_dict()`` 输出, 字段较多且有 normal/adult 分支差异。当前
baseline 只锁顶层, 嵌套字段交给 M3 主体后续的 "嵌套 baseline" 扩展。
"""

from __future__ import annotations

from typing import List, Optional

from ._envelope import DedupSuccessEnvelope, _StrictData
from ._shared import MediaFileItem


class PendingListItem(_StrictData):
    """``GET /pending`` ``items[]`` 元素 (handler 显式返 7 字段)。

    注: handler 丢弃了 ``PendingItem.to_dict()`` 里的 ``resolved_at`` 与
    ``resolved_action`` (返回体只提供 7 字段而不是完整 9 字段)。
    """

    item_id: str
    new_file: MediaFileItem
    existing_files: List[MediaFileItem]
    match_type: str
    similarity_score: float
    status: str
    created_at: str


class PendingListData(_StrictData):
    """``GET /pending`` 的 ``data`` 子结构。"""

    items: List[PendingListItem]
    total_count: int
    page: int
    page_size: int
    total_pages: int


class PendingItemActionData(_StrictData):
    """``POST /pending/{item_id}/{approve|reject}`` 的 ``data`` 子结构。"""

    item_id: str
    status: str
    resolved_action: Optional[str] = None
    resolved_at: Optional[str] = None
    message: str


class PendingBatchActionData(_StrictData):
    """``POST /pending/batch/{approve|reject}`` 的 ``data`` 子结构。"""

    total: int
    success_count: int
    failed_count: int
    failed_ids: List[str]


GetPendingListResponse = DedupSuccessEnvelope[PendingListData]
PendingItemActionResponse = DedupSuccessEnvelope[PendingItemActionData]
PendingBatchActionResponse = DedupSuccessEnvelope[PendingBatchActionData]


__all__ = [
    "PendingListItem",
    "PendingListData",
    "PendingItemActionData",
    "PendingBatchActionData",
    "GetPendingListResponse",
    "PendingItemActionResponse",
    "PendingBatchActionResponse",
]
