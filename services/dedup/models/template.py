"""规则模板模型

定义规则模板相关的数据结构，用于预设不同的评分策略。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional


@dataclass
class TemplateWeights:
    """模板权重配置"""
    
    # 正常影视权重
    resolution: float = 1.0  # 分辨率权重
    codec: float = 1.0  # 编码权重
    source: float = 1.0  # 来源权重
    size: float = 0.5  # 文件大小权重
    
    # 成人影视权重
    chinese_sub: float = 1.0  # 中字权重
    uncensored: float = 1.0  # 无码权重
    hd: float = 0.8  # 高清权重
    
    def to_dict(self) -> dict:
        return {
            "resolution": self.resolution,
            "codec": self.codec,
            "source": self.source,
            "size": self.size,
            "chinese_sub": self.chinese_sub,
            "uncensored": self.uncensored,
            "hd": self.hd,
        }
    
    @classmethod
    def from_dict(cls, d: dict) -> "TemplateWeights":
        return cls(
            resolution=d.get("resolution", 1.0),
            codec=d.get("codec", 1.0),
            source=d.get("source", 1.0),
            size=d.get("size", 0.5),
            chinese_sub=d.get("chinese_sub", 1.0),
            uncensored=d.get("uncensored", 1.0),
            hd=d.get("hd", 0.8),
        )


@dataclass
class RuleTemplate:
    """规则模板"""
    
    name: str  # 模板名称 (唯一标识)
    display_name: str  # 显示名称
    description: str = ""  # 描述
    weights: TemplateWeights = field(default_factory=TemplateWeights)
    is_builtin: bool = False  # 是否内置模板
    created_at: str = ""  # 创建时间
    
    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "weights": self.weights.to_dict(),
            "is_builtin": self.is_builtin,
            "created_at": self.created_at,
        }
    
    @classmethod
    def from_dict(cls, d: dict) -> "RuleTemplate":
        return cls(
            name=d["name"],
            display_name=d["display_name"],
            description=d.get("description", ""),
            weights=TemplateWeights.from_dict(d.get("weights", {})),
            is_builtin=d.get("is_builtin", False),
            created_at=d.get("created_at", ""),
        )
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_json(cls, s: str) -> "RuleTemplate":
        return cls.from_dict(json.loads(s))


# 内置模板定义
BUILTIN_TEMPLATES: List[RuleTemplate] = [
    RuleTemplate(
        name="quality_first",
        display_name="画质优先",
        description="优先保留高分辨率、高质量编码的版本",
        weights=TemplateWeights(
            resolution=1.5,
            codec=1.2,
            source=1.0,
            size=0.3,
            chinese_sub=0.8,
            uncensored=0.8,
            hd=1.0,
        ),
        is_builtin=True,
    ),
    RuleTemplate(
        name="chinese_sub_first",
        display_name="中字优先",
        description="优先保留有中文字幕的版本 (适用于成人内容)",
        weights=TemplateWeights(
            resolution=0.8,
            codec=0.8,
            source=0.6,
            size=0.2,
            chinese_sub=2.0,
            uncensored=1.0,
            hd=0.8,
        ),
        is_builtin=True,
    ),
    RuleTemplate(
        name="size_first",
        display_name="体积优先",
        description="优先保留文件体积较大的版本 (通常质量更好)",
        weights=TemplateWeights(
            resolution=0.8,
            codec=0.8,
            source=0.6,
            size=2.0,
            chinese_sub=0.8,
            uncensored=0.8,
            hd=0.6,
        ),
        is_builtin=True,
    ),
    RuleTemplate(
        name="source_first",
        display_name="来源优先",
        description="优先保留高质量来源 (REMUX > BluRay > WEB-DL)",
        weights=TemplateWeights(
            resolution=1.0,
            codec=0.8,
            source=1.8,
            size=0.4,
            chinese_sub=0.8,
            uncensored=0.8,
            hd=0.8,
        ),
        is_builtin=True,
    ),
    RuleTemplate(
        name="balanced",
        display_name="均衡模式",
        description="各项指标均衡考虑",
        weights=TemplateWeights(
            resolution=1.0,
            codec=1.0,
            source=1.0,
            size=0.5,
            chinese_sub=1.0,
            uncensored=1.0,
            hd=0.8,
        ),
        is_builtin=True,
    ),
]


def get_builtin_template(name: str) -> Optional[RuleTemplate]:
    """获取内置模板"""
    for t in BUILTIN_TEMPLATES:
        if t.name == name:
            return t
    return None
