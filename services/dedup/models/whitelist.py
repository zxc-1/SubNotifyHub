"""白名单模型

定义白名单相关的数据结构，用于保护特定文件或目录不被清理。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Literal, Optional


@dataclass
class WhitelistItem:
    """白名单条目"""

    item_id: str  # 唯一标识
    item_type: Literal["file", "directory"]  # 类型：文件或目录
    path: str  # 文件或目录路径
    reason: str = ""  # 添加原因
    added_at: str = ""  # 添加时间 (ISO 格式)
    added_by: str = "user"  # 添加来源 (user/auto)

    def __post_init__(self):
        if not self.added_at:
            self.added_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    def to_dict(self) -> dict:
        return {
            "item_id": self.item_id,
            "item_type": self.item_type,
            "path": self.path,
            "reason": self.reason,
            "added_at": self.added_at,
            "added_by": self.added_by,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "WhitelistItem":
        return cls(
            item_id=d["item_id"],
            item_type=d["item_type"],
            path=d["path"],
            reason=d.get("reason", ""),
            added_at=d.get("added_at", ""),
            added_by=d.get("added_by", "user"),
        )

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_json(cls, s: str) -> "WhitelistItem":
        return cls.from_dict(json.loads(s))


@dataclass
class WhitelistData:
    """白名单数据集合"""

    items: List[WhitelistItem] = field(default_factory=list)
    updated_at: str = ""  # 最后更新时间

    def __post_init__(self):
        if not self.updated_at:
            self.updated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    def add_item(self, item: WhitelistItem) -> None:
        """添加白名单条目"""
        self.items.append(item)
        self.updated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    def remove_item(self, item_id: str) -> bool:
        """移除白名单条目"""
        for i, item in enumerate(self.items):
            if item.item_id == item_id:
                self.items.pop(i)
                self.updated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
                return True
        return False

    def get_item(self, item_id: str) -> Optional[WhitelistItem]:
        """获取白名单条目"""
        for item in self.items:
            if item.item_id == item_id:
                return item
        return None

    def is_protected(self, path: str) -> bool:
        """检查路径是否受保护"""
        for item in self.items:
            if item.item_type == "file" and item.path == path:
                return True
            if item.item_type == "directory":
                directory_path = item.path.rstrip("/")
                if path == directory_path or path.startswith(f"{directory_path}/"):
                    return True
        return False

    def to_dict(self) -> dict:
        return {
            "items": [item.to_dict() for item in self.items],
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "WhitelistData":
        return cls(
            items=[WhitelistItem.from_dict(item) for item in d.get("items", [])],
            updated_at=d.get("updated_at", ""),
        )

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_json(cls, s: str) -> "WhitelistData":
        return cls.from_dict(json.loads(s))
