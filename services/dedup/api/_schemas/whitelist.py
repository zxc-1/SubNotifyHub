# -*- coding: utf-8 -*-
"""Whitelist module response schemas: list / add-file / add-directory / remove."""

from __future__ import annotations

from typing import List, Optional

from ._envelope import DedupSuccessEnvelope, _StrictData


class WhitelistItem(_StrictData):
    """白名单单项 (列表 + add-* 共用)。"""

    item_id: str
    item_type: str
    path: str
    added_at: Optional[str] = None
    reason: Optional[str] = None


class WhitelistListData(_StrictData):
    """``GET /whitelist`` 的 ``data`` 子结构。"""

    items: List[WhitelistItem]
    total_count: int
    page: int
    page_size: int
    total_pages: int


class WhitelistAddedData(_StrictData):
    """``POST /whitelist/file`` 与 ``/whitelist/directory`` 的 ``data`` 子结构。"""

    item_id: str
    item_type: str
    path: str
    added_at: Optional[str] = None
    message: str


class WhitelistRemovedData(_StrictData):
    """``DELETE /whitelist/{item_id}`` 的 ``data`` 子结构。"""

    item_id: str
    removed: bool
    message: str


GetWhitelistResponse = DedupSuccessEnvelope[WhitelistListData]
AddWhitelistResponse = DedupSuccessEnvelope[WhitelistAddedData]
RemoveWhitelistResponse = DedupSuccessEnvelope[WhitelistRemovedData]


__all__ = [
    "WhitelistItem",
    "WhitelistListData",
    "WhitelistAddedData",
    "WhitelistRemovedData",
    "GetWhitelistResponse",
    "AddWhitelistResponse",
    "RemoveWhitelistResponse",
]
