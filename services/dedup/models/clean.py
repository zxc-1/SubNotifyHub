"""清理操作模型"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Literal, Optional


@dataclass
class CleanRequest:
    """清理请求

    Notes:
        - ``task_id`` 可选，显式绑定清理操作到某次扫描任务，使 Cleaner 能从
          TaskStore 水合文件/组缓存，从而：
          1) 正确上报 released_size / path / name；
          2) 让白名单检查命中真实路径 (修复 /clean/* 端点上的空缓存绕过)。
          若为 None, Cleaner 会回退到最近一次完成的扫描任务 (与 FileOps 一致)。
    """

    file_ids: List[str] = field(default_factory=list)
    action: Literal["move", "trash", "delete"] = "move"
    target_dir: Optional[str] = None
    dry_run: bool = False
    task_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CleanRequest":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class CleanFileDetail:
    """清理文件详情（用于预览报告）"""

    file_id: str
    path: str
    name: str
    size: int
    status: Literal["pending", "success", "failed", "skipped"] = "pending"
    reason: str = ""  # 跳过或失败的原因

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class CleanResult:
    """清理结果"""

    success_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0
    released_size: int = 0
    failed_files: List[Dict[str, str]] = field(default_factory=list)
    # 详细文件列表（用于 dry_run 预览）
    file_details: List[CleanFileDetail] = field(default_factory=list)
    # 受影响的重复组 ID 列表
    affected_groups: List[str] = field(default_factory=list)
    # 是否为 dry_run 模式
    is_dry_run: bool = False

    def to_dict(self) -> Dict[str, Any]:
        result = asdict(self)
        # 转换 file_details 为字典列表
        result["file_details"] = [d.to_dict() if hasattr(d, "to_dict") else d for d in self.file_details]
        return result

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CleanResult":
        # 处理 file_details
        file_details = data.pop("file_details", [])
        result = cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        result.file_details = [CleanFileDetail(**d) if isinstance(d, dict) else d for d in file_details]
        return result

    @classmethod
    def from_json(cls, json_str: str) -> "CleanResult":
        return cls.from_dict(json.loads(json_str))
