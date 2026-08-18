"""媒体文件和重复组模型"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Literal, Optional

from .provenance import MediaProvenance
from .scoring import ScoreBreakdown


@dataclass
class MediaFile:
    """媒体文件"""

    file_id: str
    path: str
    name: str
    size: int
    sha1: Optional[str] = None
    pick_code: Optional[str] = None
    mtime: Optional[str] = None  # 文件修改时间 ISO 8601
    file_status: Literal["new", "modified", "existing"] = "existing"  # 增量扫描状态
    resolution: Optional[str] = None
    codec: Optional[str] = None
    source: Optional[str] = None
    hdr_type: Optional[str] = None
    audio_format: Optional[str] = None
    release_group: Optional[str] = None
    subtitle_type: Optional[str] = None
    mosaic_status: Optional[str] = None
    studio: Optional[str] = None
    special_tags: List[str] = field(default_factory=list)
    has_chinese_sub: bool = False
    is_uncensored: bool = False
    quality_score: float = 0.0
    score_breakdown: Optional[ScoreBreakdown] = None
    is_recommended: bool = False
    media_id: Optional[str] = None
    is_adult: bool = False
    data_source: Literal["115", "emby", "local", "unknown"] = "115"
    is_directory: bool = False  # 是否为目录
    parent_id: Optional[int] = None
    provenance: Optional[MediaProvenance] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        if self.score_breakdown:
            if not isinstance(self.score_breakdown, dict):
                d["score_breakdown"] = self.score_breakdown.to_dict()
        if self.provenance:
            if hasattr(self.provenance, "to_dict"):
                d["provenance"] = self.provenance.to_dict()
            elif isinstance(self.provenance, dict):
                d["provenance"] = dict(self.provenance)
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MediaFile":
        data = data.copy()
        sb = data.get("score_breakdown")
        if isinstance(sb, dict):
            data["score_breakdown"] = ScoreBreakdown.from_dict(sb)
        elif sb is None:
            data["score_breakdown"] = None
        provenance = data.get("provenance")
        if isinstance(provenance, dict):
            data["provenance"] = MediaProvenance.from_dict(provenance)
        elif provenance is None:
            data["provenance"] = None
        valid = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in valid})

    @classmethod
    def from_json(cls, json_str: str) -> "MediaFile":
        return cls.from_dict(json.loads(json_str))


@dataclass
class DuplicateGroup:
    """重复组"""

    group_id: str
    media_title: str
    media_id: str
    media_type: Literal["movie", "tv", "adult"]
    match_type: Literal["sha1", "media_id", "similar"] = "media_id"
    file_count: int = 0
    total_size: int = 0
    reclaimable_size: int = 0
    files: List[MediaFile] = field(default_factory=list)
    recommended_file_id: str = ""
    best_score: float = 0.0
    worst_score: float = 0.0
    is_exact_duplicate: bool = False
    poster_path: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["files"] = [f.to_dict() if isinstance(f, MediaFile) else f for f in self.files]
        return d

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DuplicateGroup":
        data = data.copy()
        files = [MediaFile.from_dict(f) if isinstance(f, dict) else f for f in data.pop("files", [])]
        valid = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in valid}, files=files)

    @classmethod
    def from_json(cls, json_str: str) -> "DuplicateGroup":
        return cls.from_dict(json.loads(json_str))


@dataclass
class DetectorConfig:
    """检测器配置"""

    enable_sha1_match: bool = True
    enable_media_id_match: bool = True
    enable_similarity_match: bool = True
    similarity_threshold: float = 0.8
    size_diff_threshold: float = 0.5

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DetectorConfig":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
