# -*- coding: utf-8 -*-
"""Sources module response schemas: 115 downpaths / 115 folders / emby libraries."""

from __future__ import annotations

from typing import List, Optional

from ._envelope import DedupSuccessEnvelope, _StrictData


class Cloud115DownpathItem(_StrictData):
    cid: int
    name: str
    selected: bool


class Cloud115DownpathsData(_StrictData):
    """``GET /sources/115/downpaths`` 的 ``data`` 子结构。"""

    folders: List[Cloud115DownpathItem]


class Cloud115FolderItem(_StrictData):
    """``GET /sources/115/folders`` ``folders[]`` 元素 (handler 显式 2 字段, sources.py:149)。

    注: handler 在 ``out.append({"cid": fc, "name": name})`` 时只放 2 字段
    (parent_cid / file_count 等从来没写进去, UI 横盘也不用)。
    与 ``Cloud115DownpathItem`` 的区别: 后者额外有 ``selected`` 字段。
    """

    cid: int
    name: str


class Cloud115FoldersData(_StrictData):
    """``GET /sources/115/folders`` 的 ``data`` 子结构。"""

    cid: int
    offset: int
    limit: int
    total: Optional[int] = None
    folders: List[Cloud115FolderItem]


class EmbyLibraryItem(_StrictData):
    """``GET /sources/emby/libraries`` ``libraries[]`` 元素 (handler 显式 4 字段, sources.py:216-223)。

    注: ``item_id`` 在 handler 里是 ``str(lib.get("ItemId") or lib.get("Id") or "").strip() or None``,
    所以可能为 None。``locations`` 来自 ``lib.get("Locations") or []``, 元素是路径字符串。
    """

    name: str
    collection_type: str
    item_id: Optional[str] = None
    locations: List[str]


class EmbyLibrariesData(_StrictData):
    """``GET /sources/emby/libraries`` 的 ``data`` 子结构。"""

    libraries: List[EmbyLibraryItem]


GetCloud115DownpathsResponse = DedupSuccessEnvelope[Cloud115DownpathsData]
GetCloud115FoldersResponse = DedupSuccessEnvelope[Cloud115FoldersData]
GetEmbyLibrariesResponse = DedupSuccessEnvelope[EmbyLibrariesData]


__all__ = [
    "Cloud115DownpathItem",
    "Cloud115DownpathsData",
    "Cloud115FolderItem",
    "Cloud115FoldersData",
    "EmbyLibraryItem",
    "EmbyLibrariesData",
    "GetCloud115DownpathsResponse",
    "GetCloud115FoldersResponse",
    "GetEmbyLibrariesResponse",
]
