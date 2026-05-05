"""操作日志模型

定义操作日志相关的数据结构，用于记录清理操作和支持撤销。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Literal


@dataclass
class OperationFile:
    """操作涉及的文件"""

    file_id: str
    path: str
    name: str
    size: int
    original_path: str  # 原始路径
    target_path: str = ""  # 目标路径 (move 操作)

    def to_dict(self) -> dict:
        return {
            "file_id": self.file_id,
            "path": self.path,
            "name": self.name,
            "size": self.size,
            "original_path": self.original_path,
            "target_path": self.target_path,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "OperationFile":
        return cls(
            file_id=d["file_id"],
            path=d["path"],
            name=d["name"],
            size=d["size"],
            original_path=d["original_path"],
            target_path=d.get("target_path", ""),
        )


@dataclass
class OperationLogEntry:
    """操作日志条目"""

    op_id: str  # 操作 ID
    op_type: Literal["move", "trash", "delete"]  # 操作类型
    files: List[OperationFile] = field(default_factory=list)  # 涉及的文件
    total_size: int = 0  # 总大小
    file_count: int = 0  # 文件数量
    status: Literal["success", "partial", "failed"] = "success"  # 状态
    can_undo: bool = True  # 是否可撤销
    created_at: str = ""  # 创建时间
    undone_at: str = ""  # 撤销时间 (如果已撤销)
    error_message: str = ""  # 错误信息

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        if not self.file_count:
            self.file_count = len(self.files)
        if not self.total_size:
            self.total_size = sum(f.size for f in self.files)
        # delete 操作不可撤销
        if self.op_type == "delete":
            self.can_undo = False

    def to_dict(self) -> dict:
        return {
            "op_id": self.op_id,
            "op_type": self.op_type,
            "files": [f.to_dict() for f in self.files],
            "total_size": self.total_size,
            "file_count": self.file_count,
            "status": self.status,
            "can_undo": self.can_undo,
            "created_at": self.created_at,
            "undone_at": self.undone_at,
            "error_message": self.error_message,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "OperationLogEntry":
        return cls(
            op_id=d["op_id"],
            op_type=d["op_type"],
            files=[OperationFile.from_dict(f) for f in d.get("files", [])],
            total_size=d.get("total_size", 0),
            file_count=d.get("file_count", 0),
            status=d.get("status", "success"),
            can_undo=d.get("can_undo", True),
            created_at=d.get("created_at", ""),
            undone_at=d.get("undone_at", ""),
            error_message=d.get("error_message", ""),
        )

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_json(cls, s: str) -> "OperationLogEntry":
        return cls.from_dict(json.loads(s))


@dataclass
class UndoResult:
    """撤销操作结果"""

    op_id: str
    success: bool
    restored_count: int = 0  # 恢复的文件数
    failed_count: int = 0  # 失败的文件数
    error_message: str = ""
    error_code: str = ""  # 错误码: "not_found" | "already_undone" | "not_undoable" | "partial_failure" | ""

    def to_dict(self) -> dict:
        return {
            "op_id": self.op_id,
            "success": self.success,
            "restored_count": self.restored_count,
            "failed_count": self.failed_count,
            "error_message": self.error_message,
            "error_code": self.error_code,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "UndoResult":
        return cls(
            op_id=d["op_id"],
            success=d["success"],
            restored_count=d.get("restored_count", 0),
            failed_count=d.get("failed_count", 0),
            error_message=d.get("error_message", ""),
            error_code=d.get("error_code", ""),
        )

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_json(cls, s: str) -> "UndoResult":
        return cls.from_dict(json.loads(s))
