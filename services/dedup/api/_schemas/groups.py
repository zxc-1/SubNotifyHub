# -*- coding: utf-8 -*-
"""Groups module response schemas: list / detail.

注: ``DuplicateGroup`` 的 ``files[]`` 字段在 detail handler 里**显式只返回 13
个字段** (groups.py:175-206), 跟 ``MediaFile.to_dict()`` 完整 24 字段不同 —
所以 ``GroupFileItem`` 写 detail handler 实际抄出的字段, 不是直接镜像
MediaFile。
"""

from __future__ import annotations

from typing import Dict, List, Literal, Optional

from ._envelope import DedupSuccessEnvelope, _StrictData


class GroupFileScoreBreakdownItem(_StrictData):
    """``GET /groups/{id}`` 文件子项的 ``score_breakdown``.

    handler 里只显式取 ``total`` + ``details``, 不是完整的 ScoreBreakdown.to_dict()
    (那个有 11 个字段)。
    """

    total: float
    details: Dict[str, float]


class GroupFileItem(_StrictData):
    """``GET /groups/{id}`` ``data.files[]`` 元素（``GET /groups`` 列表项的 ``files[]`` 同形）。

    base 13 字段 + score_breakdown (Optional) + 6 个 normal/adult 二选三字段 (Optional)。
    handler 在 normal 分支返回 hdr_type/audio_format/release_group, 在 adult
    分支返回 subtitle_type/mosaic_status/studio。Pydantic 用 Optional 接两种。
    """

    file_id: str
    path: str
    name: str
    size: int
    sha1: Optional[str] = None
    pick_code: Optional[str] = None
    resolution: Optional[str] = None
    codec: Optional[str] = None
    source: Optional[str] = None
    quality_score: float
    is_recommended: bool
    is_adult: bool
    data_source: str
    score_breakdown: Optional[GroupFileScoreBreakdownItem] = None
    # adult 分支
    subtitle_type: Optional[str] = None
    mosaic_status: Optional[str] = None
    studio: Optional[str] = None
    # normal 分支
    hdr_type: Optional[str] = None
    audio_format: Optional[str] = None
    release_group: Optional[str] = None


class GroupSummaryItem(_StrictData):
    """``GET /groups`` 列表元素：组汇总 13 字段 + 反查键 + 本组文件（卡片直接列出每个版本）。"""

    group_id: str
    media_title: str
    media_id: Optional[str] = None
    # POST /groups/media 的键：通常等于 media_id；裸 tmdb:<id> 但确认是剧集时为 tmdb:<id>|tv
    media_lookup_id: Optional[str] = None
    media_type: str
    match_type: str
    file_count: int
    total_size: int
    reclaimable_size: int
    recommended_file_id: str
    best_score: Optional[float] = None
    worst_score: Optional[float] = None
    is_exact_duplicate: bool
    poster_url: Optional[str] = None
    files: List[GroupFileItem]


class GroupFiltersItem(_StrictData):
    """``data.filters`` 子对象 (3 个查询条件)。"""

    media_type: Optional[str] = None
    match_type: Optional[str] = None
    path_filter: Optional[str] = None


class GroupSnapshotSummaryItem(_StrictData):
    """``data.snapshot_summary``：当前快照全量统计，与本次请求的筛选 / 分页无关。

    快照未就绪（stale / building）时全为 0、``by_media_type`` 为空对象。
    """

    groups: int
    files: int
    reclaimable_size: int
    by_media_type: Dict[str, int]


class GroupListData(_StrictData):
    """``GET /groups`` 的 ``data`` 子结构。"""

    groups: List[GroupSummaryItem]
    total_count: int
    page: int
    page_size: int
    total_pages: int
    sort_by: str
    sort_order: str
    filters: GroupFiltersItem
    index_status: str
    task_id: Optional[str] = None
    snapshot_summary: GroupSnapshotSummaryItem


class GroupDetailData(_StrictData):
    """``GET /groups/{id}`` 的 ``data`` 子结构 (13 + 反查键 + files[])。"""

    group_id: str
    media_title: str
    media_id: Optional[str] = None
    media_lookup_id: Optional[str] = None
    media_type: str
    match_type: str
    file_count: int
    total_size: int
    reclaimable_size: int
    recommended_file_id: str
    best_score: Optional[float] = None
    worst_score: Optional[float] = None
    is_exact_duplicate: bool
    poster_url: Optional[str] = None
    files: List[GroupFileItem]


class GroupMediaInfoItem(_StrictData):
    """``POST /groups/media`` 单个反查键的结果；未匹配时除 ``matched`` 外全为 null。

    ``poster_url`` / ``backdrop_url`` 是懒加载端点 ``GET /groups/media/image`` 的 URL，加载时才暖进本地缓存。
    """

    matched: bool
    kind: Optional[Literal["movie", "tv"]] = None
    title: Optional[str] = None
    year: Optional[int] = None
    rating: Optional[float] = None
    poster_url: Optional[str] = None
    backdrop_url: Optional[str] = None


class GroupMediaData(_StrictData):
    """``POST /groups/media`` 的 ``data``：键为请求里的原始反查键（列表项 ``media_lookup_id``），每个键都有一项。"""

    items: Dict[str, GroupMediaInfoItem]


GetGroupsListResponse = DedupSuccessEnvelope[GroupListData]
GetGroupDetailResponse = DedupSuccessEnvelope[GroupDetailData]
GetGroupMediaResponse = DedupSuccessEnvelope[GroupMediaData]


__all__ = [
    "GroupSummaryItem",
    "GroupFiltersItem",
    "GroupSnapshotSummaryItem",
    "GroupListData",
    "GroupFileScoreBreakdownItem",
    "GroupFileItem",
    "GroupDetailData",
    "GroupMediaInfoItem",
    "GroupMediaData",
    "GetGroupsListResponse",
    "GetGroupDetailResponse",
    "GetGroupMediaResponse",
]
