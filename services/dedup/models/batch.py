"""批量操作模型

定义批量选择和批量清理相关的数据结构。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional


@dataclass
class BatchSelectCriteria:
    """批量选择条件"""
    
    # 分辨率筛选
    resolution: Optional[List[str]] = None  # ["4K", "1080p", "720p", "480p"]
    exclude_resolution: Optional[List[str]] = None  # 排除的分辨率
    
    # 编码筛选
    codec: Optional[List[str]] = None  # ["HEVC", "AVC"]
    exclude_codec: Optional[List[str]] = None
    
    # 来源筛选
    source: Optional[List[str]] = None  # ["REMUX", "BluRay", "WEB-DL"]
    exclude_source: Optional[List[str]] = None
    
    # 成人内容筛选
    has_chinese_sub: Optional[bool] = None  # 是否有中字
    is_uncensored: Optional[bool] = None  # 是否无码
    
    # 文件大小筛选 (字节)
    min_size: Optional[int] = None
    max_size: Optional[int] = None
    
    # 评分筛选
    min_score: Optional[float] = None
    max_score: Optional[float] = None
    
    # 特殊选项
    select_non_recommended: bool = False  # 选择所有非推荐版本
    select_lowest_score: bool = False  # 选择每组中评分最低的
    
    def to_dict(self) -> dict:
        return {
            "resolution": self.resolution,
            "exclude_resolution": self.exclude_resolution,
            "codec": self.codec,
            "exclude_codec": self.exclude_codec,
            "source": self.source,
            "exclude_source": self.exclude_source,
            "has_chinese_sub": self.has_chinese_sub,
            "is_uncensored": self.is_uncensored,
            "min_size": self.min_size,
            "max_size": self.max_size,
            "min_score": self.min_score,
            "max_score": self.max_score,
            "select_non_recommended": self.select_non_recommended,
            "select_lowest_score": self.select_lowest_score,
        }
    
    @classmethod
    def from_dict(cls, d: dict) -> "BatchSelectCriteria":
        return cls(
            resolution=d.get("resolution"),
            exclude_resolution=d.get("exclude_resolution"),
            codec=d.get("codec"),
            exclude_codec=d.get("exclude_codec"),
            source=d.get("source"),
            exclude_source=d.get("exclude_source"),
            has_chinese_sub=d.get("has_chinese_sub"),
            is_uncensored=d.get("is_uncensored"),
            min_size=d.get("min_size"),
            max_size=d.get("max_size"),
            min_score=d.get("min_score"),
            max_score=d.get("max_score"),
            select_non_recommended=d.get("select_non_recommended", False),
            select_lowest_score=d.get("select_lowest_score", False),
        )


@dataclass
class BatchSelectRequest:
    """批量选择请求"""
    
    group_ids: Optional[List[str]] = None  # 指定的重复组 ID (None 表示所有)
    criteria: BatchSelectCriteria = field(default_factory=BatchSelectCriteria)
    
    def to_dict(self) -> dict:
        return {
            "group_ids": self.group_ids,
            "criteria": self.criteria.to_dict(),
        }
    
    @classmethod
    def from_dict(cls, d: dict) -> "BatchSelectRequest":
        return cls(
            group_ids=d.get("group_ids"),
            criteria=BatchSelectCriteria.from_dict(d.get("criteria", {})),
        )
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_json(cls, s: str) -> "BatchSelectRequest":
        return cls.from_dict(json.loads(s))


@dataclass
class BatchSelectResult:
    """批量选择结果"""
    
    selected_file_ids: List[str] = field(default_factory=list)  # 选中的文件 ID
    selected_count: int = 0  # 选中数量
    total_size: int = 0  # 总大小
    group_count: int = 0  # 涉及的重复组数量
    
    def to_dict(self) -> dict:
        return {
            "selected_file_ids": self.selected_file_ids,
            "selected_count": self.selected_count,
            "total_size": self.total_size,
            "group_count": self.group_count,
        }
    
    @classmethod
    def from_dict(cls, d: dict) -> "BatchSelectResult":
        return cls(
            selected_file_ids=d.get("selected_file_ids", []),
            selected_count=d.get("selected_count", 0),
            total_size=d.get("total_size", 0),
            group_count=d.get("group_count", 0),
        )
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_json(cls, s: str) -> "BatchSelectResult":
        return cls.from_dict(json.loads(s))


@dataclass
class BatchCleanRequest:
    """批量清理请求"""
    
    file_ids: List[str] = field(default_factory=list)  # 要清理的文件 ID
    action: Literal["move", "trash", "delete"] = "trash"  # 清理方式
    target_dir: str = ""  # 目标目录 (move 操作)
    dry_run: bool = False  # 模拟运行
    skip_whitelist: bool = True  # 跳过白名单文件
    
    def to_dict(self) -> dict:
        return {
            "file_ids": self.file_ids,
            "action": self.action,
            "target_dir": self.target_dir,
            "dry_run": self.dry_run,
            "skip_whitelist": self.skip_whitelist,
        }
    
    @classmethod
    def from_dict(cls, d: dict) -> "BatchCleanRequest":
        return cls(
            file_ids=d.get("file_ids", []),
            action=d.get("action", "trash"),
            target_dir=d.get("target_dir", ""),
            dry_run=d.get("dry_run", False),
            skip_whitelist=d.get("skip_whitelist", True),
        )
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_json(cls, s: str) -> "BatchCleanRequest":
        return cls.from_dict(json.loads(s))


@dataclass
class BatchCleanResult:
    """批量清理结果"""
    
    success_count: int = 0  # 成功数量
    failed_count: int = 0  # 失败数量
    skipped_count: int = 0  # 跳过数量 (白名单)
    total_size_cleaned: int = 0  # 清理的总大小
    failed_files: List[Dict] = field(default_factory=list)  # 失败的文件详情
    op_id: str = ""  # 操作日志 ID (用于撤销)
    
    def to_dict(self) -> dict:
        return {
            "success_count": self.success_count,
            "failed_count": self.failed_count,
            "skipped_count": self.skipped_count,
            "total_size_cleaned": self.total_size_cleaned,
            "failed_files": self.failed_files,
            "op_id": self.op_id,
        }
    
    @classmethod
    def from_dict(cls, d: dict) -> "BatchCleanResult":
        return cls(
            success_count=d.get("success_count", 0),
            failed_count=d.get("failed_count", 0),
            skipped_count=d.get("skipped_count", 0),
            total_size_cleaned=d.get("total_size_cleaned", 0),
            failed_files=d.get("failed_files", []),
            op_id=d.get("op_id", ""),
        )
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_json(cls, s: str) -> "BatchCleanResult":
        return cls.from_dict(json.loads(s))
