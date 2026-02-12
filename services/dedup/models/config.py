"""配置模型"""

from __future__ import annotations
import json
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Literal

from .scoring import ScoringConfig
from .monitor import MonitorConfig


@dataclass
class DedupConfig:
    """媒体管理配置"""
    adult_dirs: List[str] = field(default_factory=lambda: ["/AV", "/JAV", "/成人"])
    scoring_config: ScoringConfig = field(default_factory=ScoringConfig)
    clean_mode: Literal["move", "trash", "delete"] = "move"
    clean_target_dir: str = "/待清理"
    monitor_config: MonitorConfig = field(default_factory=MonitorConfig)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "adult_dirs": self.adult_dirs,
            "scoring_config": self.scoring_config.to_dict(),
            "clean_mode": self.clean_mode,
            "clean_target_dir": self.clean_target_dir,
            "monitor_config": self.monitor_config.to_dict(),
        }
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DedupConfig":
        return cls(
            adult_dirs=data.get("adult_dirs", ["/AV", "/JAV", "/成人"]),
            scoring_config=ScoringConfig.from_dict(data.get("scoring_config", {})),
            clean_mode=data.get("clean_mode", "move"),
            clean_target_dir=data.get("clean_target_dir", "/待清理"),
            monitor_config=MonitorConfig.from_dict(data.get("monitor_config", {})),
        )
    
    @classmethod
    def from_json(cls, json_str: str) -> "DedupConfig":
        return cls.from_dict(json.loads(json_str))
