"""扫描任务模型"""

from __future__ import annotations
import json
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Literal, Optional


@dataclass
class ScanOptions:
    """扫描选项"""
    target: Literal["115", "emby", "all"] = "all"
    video_only: bool = True
    recursive: bool = True
    path_filter: Optional[str] = None
    # 115: restrict scan to a directory cid (preferred over path_filter)
    scope_cid: Optional[int] = None
    # Emby: restrict scan to a library (VirtualFolder) by name (preferred over path_filter)
    emby_library: Optional[str] = None
    incremental: bool = False

    # --- Backward/forward compatibility ---
    # Some services expect `scan_target` and `scan_paths` (older schema).
    # Keep them as properties so API can still pass `target/path_filter`.

    @property
    def scan_target(self) -> str:
        return str(self.target)

    @property
    def scan_paths(self) -> List[str]:
        if self.path_filter:
            return [str(self.path_filter)]
        return []
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScanOptions":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
    
    @classmethod
    def from_json(cls, json_str: str) -> "ScanOptions":
        return cls.from_dict(json.loads(json_str))


@dataclass
class ScanTaskStatus:
    """扫描任务状态"""
    task_id: str
    created_at: Optional[str] = None
    status: Literal["pending", "running", "completed", "failed", "cancelled", "paused"] = "pending"
    progress: float = 0.0
    scanned_count: int = 0
    total_count: int = 0
    current_path: Optional[str] = None
    duplicate_groups: int = 0
    duplicate_files: int = 0
    reclaimable_size: int = 0
    error_message: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    failed_files: List[str] = field(default_factory=list)
    estimated_remaining_seconds: Optional[int] = None
    scan_speed: float = 0.0
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScanTaskStatus":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
    
    @classmethod
    def from_json(cls, json_str: str) -> "ScanTaskStatus":
        return cls.from_dict(json.loads(json_str))
