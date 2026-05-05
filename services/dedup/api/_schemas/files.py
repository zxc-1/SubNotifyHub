# -*- coding: utf-8 -*-
"""Files module response schemas: detail / recommend / clean / whitelist / batch-whitelist / thumbnail."""

from __future__ import annotations

from typing import List, Optional

from ._envelope import DedupSuccessEnvelope, _StrictData
from ._shared import ScoreBreakdownItem


class FileDetailData(_StrictData):
    """``GET /files/{file_id}`` 的 ``data`` 子结构 (22 字段, normal/adult 两种)。

    ``score_breakdown`` 是嵌套 dict, 子结构后续 baseline 再扩。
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
    quality_score: Optional[float] = None
    is_recommended: bool
    is_adult: bool
    data_source: Optional[str] = None
    score_breakdown: Optional[ScoreBreakdownItem] = None
    subtitle_type: Optional[str] = None
    mosaic_status: Optional[str] = None
    studio: Optional[str] = None
    hdr_type: Optional[str] = None
    audio_format: Optional[str] = None
    release_group: Optional[str] = None
    group_id: Optional[str] = None
    group_title: Optional[str] = None
    thumbnail_url: Optional[str] = None


class FileRecommendData(_StrictData):
    """``POST /files/{file_id}/recommend`` 的 ``data`` 子结构。"""

    file_id: str
    group_id: Optional[str] = None
    old_recommended_id: Optional[str] = None
    new_reclaimable_size: int
    message: str


class FileCleanData(_StrictData):
    """``POST /files/{file_id}/clean`` 的 ``data`` 子结构。"""

    file_id: str
    action: str
    released_size: int
    target_path: Optional[str] = None
    message: str


class FileWhitelistAddedData(_StrictData):
    """``POST /files/{file_id}/whitelist`` 的 ``data`` 子结构。"""

    file_id: str
    added: bool
    message: str


class FilesWhitelistBatchData(_StrictData):
    """``POST /files/whitelist/batch`` 的 ``data`` 子结构。"""

    success_count: int
    failed_count: int
    failed_ids: List[str]
    message: str


class FileThumbnailData(_StrictData):
    """``GET /files/{file_id}/thumbnail`` 的 ``data`` 子结构。"""

    file_id: str
    thumbnail_url: Optional[str] = None


GetFileDetailResponse = DedupSuccessEnvelope[FileDetailData]
SetFileRecommendedResponse = DedupSuccessEnvelope[FileRecommendData]
CleanFileResponse = DedupSuccessEnvelope[FileCleanData]
AddFileToWhitelistResponse = DedupSuccessEnvelope[FileWhitelistAddedData]
BatchAddFilesToWhitelistResponse = DedupSuccessEnvelope[FilesWhitelistBatchData]
GetFileThumbnailResponse = DedupSuccessEnvelope[FileThumbnailData]


__all__ = [
    "FileDetailData",
    "FileRecommendData",
    "FileCleanData",
    "FileWhitelistAddedData",
    "FilesWhitelistBatchData",
    "FileThumbnailData",
    "GetFileDetailResponse",
    "SetFileRecommendedResponse",
    "CleanFileResponse",
    "AddFileToWhitelistResponse",
    "BatchAddFilesToWhitelistResponse",
    "GetFileThumbnailResponse",
]
