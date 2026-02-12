"""入库监控模型"""

from __future__ import annotations
import json
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, Literal, Optional

from .media import MediaFile


@dataclass
class MonitorConfig:
    """监控配置"""
    enabled: bool = False
    strategy: Literal["notify", "merge", "keep_best", "pending"] = "notify"
    score_threshold: float = 0.8
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MonitorConfig":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
    
    @classmethod
    def from_json(cls, json_str: str) -> "MonitorConfig":
        return cls.from_dict(json.loads(json_str))


@dataclass
class DuplicateMatch:
    """重复匹配结果"""
    new_file: MediaFile
    existing_file: MediaFile
    new_score: float
    existing_score: float
    score_diff: float
    match_type: Literal["exact", "similar"] = "exact"
    similarity: float = 1.0
    recommended_action: Literal["keep_new", "keep_existing", "keep_both", "pending"] = "pending"
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "new_file": self.new_file.to_dict(),
            "existing_file": self.existing_file.to_dict(),
            "new_score": self.new_score,
            "existing_score": self.existing_score,
            "score_diff": self.score_diff,
            "match_type": self.match_type,
            "similarity": self.similarity,
            "recommended_action": self.recommended_action,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DuplicateMatch":
        data = data.copy()
        data["new_file"] = MediaFile.from_dict(data["new_file"])
        data["existing_file"] = MediaFile.from_dict(data["existing_file"])
        return cls(**data)


@dataclass
class MonitorLog:
    """监控日志"""
    log_id: str = ""
    timestamp: str = ""
    file_path: str = ""
    file_name: str = ""
    media_id: Optional[str] = None
    duplicate_of: Optional[str] = None
    new_score: Optional[float] = None
    existing_score: Optional[float] = None
    action_taken: Optional[str] = None
    result: Literal["detected", "merged", "kept_new", "kept_existing", "ignored", "pending"] = "detected"
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MonitorLog":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
    
    @classmethod
    def from_json(cls, json_str: str) -> "MonitorLog":
        return cls.from_dict(json.loads(json_str))
