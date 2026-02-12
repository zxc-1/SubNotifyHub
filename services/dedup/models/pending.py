"""待确认队列模型

定义待确认队列相关的数据结构，用于入库监控检测到重复时的人工确认。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Literal, Optional

from .media import MediaFile


@dataclass
class PendingItem:
    """待确认条目"""
    
    item_id: str  # 唯一标识
    new_file: MediaFile  # 新入库的文件
    existing_files: List[MediaFile] = field(default_factory=list)  # 已存在的重复文件
    match_type: Literal["sha1", "media_id", "similarity"] = "media_id"  # 匹配类型
    similarity_score: float = 0.0  # 相似度分数 (仅 similarity 类型)
    status: Literal["pending", "approved", "rejected", "expired"] = "pending"
    created_at: str = ""  # 创建时间
    resolved_at: str = ""  # 处理时间
    resolved_action: str = ""  # 处理动作 (keep_new/keep_old/merge/ignore)
    
    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    
    def to_dict(self) -> dict:
        return {
            "item_id": self.item_id,
            "new_file": self.new_file.to_dict(),
            "existing_files": [f.to_dict() for f in self.existing_files],
            "match_type": self.match_type,
            "similarity_score": self.similarity_score,
            "status": self.status,
            "created_at": self.created_at,
            "resolved_at": self.resolved_at,
            "resolved_action": self.resolved_action,
        }
    
    @classmethod
    def from_dict(cls, d: dict) -> "PendingItem":
        return cls(
            item_id=d["item_id"],
            new_file=MediaFile.from_dict(d["new_file"]),
            existing_files=[MediaFile.from_dict(f) for f in d.get("existing_files", [])],
            match_type=d.get("match_type", "media_id"),
            similarity_score=d.get("similarity_score", 0.0),
            status=d.get("status", "pending"),
            created_at=d.get("created_at", ""),
            resolved_at=d.get("resolved_at", ""),
            resolved_action=d.get("resolved_action", ""),
        )
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_json(cls, s: str) -> "PendingItem":
        return cls.from_dict(json.loads(s))


@dataclass
class PendingList:
    """待确认列表"""
    
    items: List[PendingItem] = field(default_factory=list)
    total_count: int = 0
    pending_count: int = 0
    
    def __post_init__(self):
        self.total_count = len(self.items)
        self.pending_count = sum(1 for i in self.items if i.status == "pending")
    
    def add_item(self, item: PendingItem) -> None:
        """添加待确认条目"""
        self.items.append(item)
        self.total_count = len(self.items)
        self.pending_count = sum(1 for i in self.items if i.status == "pending")
    
    def get_item(self, item_id: str) -> Optional[PendingItem]:
        """获取待确认条目"""
        for item in self.items:
            if item.item_id == item_id:
                return item
        return None
    
    def get_pending_items(self) -> List[PendingItem]:
        """获取所有待处理条目"""
        return [i for i in self.items if i.status == "pending"]
    
    def to_dict(self) -> dict:
        return {
            "items": [item.to_dict() for item in self.items],
            "total_count": self.total_count,
            "pending_count": self.pending_count,
        }
    
    @classmethod
    def from_dict(cls, d: dict) -> "PendingList":
        items = [PendingItem.from_dict(item) for item in d.get("items", [])]
        return cls(
            items=items,
            total_count=d.get("total_count", len(items)),
            pending_count=d.get("pending_count", sum(1 for i in items if i.status == "pending")),
        )
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_json(cls, s: str) -> "PendingList":
        return cls.from_dict(json.loads(s))
