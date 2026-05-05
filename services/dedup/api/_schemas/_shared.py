# -*- coding: utf-8 -*-
"""跨 module 共享的 nested schema (Phase B 引入)。

放这里的 schema 都是被多个 module 复用的:

- ``ScoreBreakdownItem``: ``MediaFile.score_breakdown`` (出现在 pending /
  files / 单文件 detail 等). 跟 ``services/dedup/models/scoring.ScoreBreakdown``
  字段对齐。
- ``MediaFileItem``: ``MediaFile.to_dict()`` 输出 (出现在 pending.items[].new_file /
  existing_files[]). 跟 ``services/dedup/models/media.MediaFile`` 字段对齐。
"""

from __future__ import annotations

from typing import Dict, List, Optional

from ._envelope import _StrictData


class ScoreBreakdownItem(_StrictData):
    """``MediaFile.score_breakdown`` 子结构 (12 字段, ``ScoreBreakdown.to_dict()``)。"""

    total: float
    details: Dict[str, float]
    resolution_score: float
    codec_score: float
    source_score: float
    hdr_score: float
    audio_score: float
    release_group_score: float
    subtitle_score: float
    mosaic_score: float
    studio_score: float
    special_tags_score: float


class MediaFileItem(_StrictData):
    """``MediaFile.to_dict()`` 输出 (27 字段)。

    asdict-driven, 字段集合跟 ``MediaFile`` dataclass 一一对应:
    file_id/path/name/size + sha1/pick_code/mtime/file_status + 视频元信息 +
    成人元信息 + special_tags + 评分 + 状态 + media_id/is_adult/data_source/is_directory。
    """

    file_id: str
    path: str
    name: str
    size: int
    sha1: Optional[str] = None
    pick_code: Optional[str] = None
    mtime: Optional[str] = None
    file_status: str
    resolution: Optional[str] = None
    codec: Optional[str] = None
    source: Optional[str] = None
    hdr_type: Optional[str] = None
    audio_format: Optional[str] = None
    release_group: Optional[str] = None
    subtitle_type: Optional[str] = None
    mosaic_status: Optional[str] = None
    studio: Optional[str] = None
    special_tags: List[str]
    has_chinese_sub: bool
    is_uncensored: bool
    quality_score: float
    score_breakdown: Optional[ScoreBreakdownItem] = None
    is_recommended: bool
    media_id: Optional[str] = None
    is_adult: bool
    data_source: str
    is_directory: bool


__all__ = [
    "ScoreBreakdownItem",
    "MediaFileItem",
]
