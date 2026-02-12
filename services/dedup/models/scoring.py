"""评分相关模型"""

from __future__ import annotations
import json
from dataclasses import dataclass, field, asdict
from typing import Any, Dict


@dataclass
class NormalScoringWeights:
    """正常影视评分权重"""
    resolution: int = 30
    codec: int = 20
    source: int = 20
    hdr: int = 10
    audio: int = 10
    release_group: int = 10
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "NormalScoringWeights":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class AdultScoringWeights:
    """成人影视评分权重"""
    subtitle: int = 25
    mosaic: int = 20
    resolution: int = 20
    source: int = 15
    studio: int = 10
    special_tags: int = 10
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AdultScoringWeights":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class ScoringConfig:
    """评分配置"""
    normal_weights: NormalScoringWeights = field(default_factory=NormalScoringWeights)
    adult_weights: AdultScoringWeights = field(default_factory=AdultScoringWeights)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "normal_weights": self.normal_weights.to_dict(),
            "adult_weights": self.adult_weights.to_dict(),
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScoringConfig":
        return cls(
            normal_weights=NormalScoringWeights.from_dict(data.get("normal_weights", {})),
            adult_weights=AdultScoringWeights.from_dict(data.get("adult_weights", {})),
        )


@dataclass
class ScoreBreakdown:
    """评分明细"""
    total: float = 0.0
    details: Dict[str, float] = field(default_factory=dict)
    resolution_score: float = 0.0
    codec_score: float = 0.0
    source_score: float = 0.0
    hdr_score: float = 0.0
    audio_score: float = 0.0
    release_group_score: float = 0.0
    subtitle_score: float = 0.0
    mosaic_score: float = 0.0
    studio_score: float = 0.0
    special_tags_score: float = 0.0
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScoreBreakdown":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
    
    @classmethod
    def from_json(cls, json_str: str) -> "ScoreBreakdown":
        return cls.from_dict(json.loads(json_str))
