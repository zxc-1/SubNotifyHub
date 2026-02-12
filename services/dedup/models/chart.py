"""图表数据模型

定义 Chart.js 兼容的图表数据结构。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class ChartDataset:
    """图表数据集"""
    
    label: str  # 数据集标签
    data: List[float] = field(default_factory=list)  # 数据值
    backgroundColor: List[str] = field(default_factory=list)  # 背景色
    borderColor: List[str] = field(default_factory=list)  # 边框色
    borderWidth: int = 1  # 边框宽度
    
    def to_dict(self) -> dict:
        result = {
            "label": self.label,
            "data": self.data,
            "borderWidth": self.borderWidth,
        }
        if self.backgroundColor:
            result["backgroundColor"] = self.backgroundColor
        if self.borderColor:
            result["borderColor"] = self.borderColor
        return result
    
    @classmethod
    def from_dict(cls, d: dict) -> "ChartDataset":
        return cls(
            label=d.get("label", ""),
            data=d.get("data", []),
            backgroundColor=d.get("backgroundColor", []),
            borderColor=d.get("borderColor", []),
            borderWidth=d.get("borderWidth", 1),
        )


@dataclass
class ChartData:
    """通用图表数据 (Chart.js 格式)"""
    
    labels: List[str] = field(default_factory=list)  # 标签
    datasets: List[ChartDataset] = field(default_factory=list)  # 数据集
    
    def to_dict(self) -> dict:
        return {
            "labels": self.labels,
            "datasets": [ds.to_dict() for ds in self.datasets],
        }
    
    @classmethod
    def from_dict(cls, d: dict) -> "ChartData":
        return cls(
            labels=d.get("labels", []),
            datasets=[ChartDataset.from_dict(ds) for ds in d.get("datasets", [])],
        )
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_json(cls, s: str) -> "ChartData":
        return cls.from_dict(json.loads(s))


# 预定义颜色方案
PIE_COLORS = [
    "#FF6384",  # 红
    "#36A2EB",  # 蓝
    "#FFCE56",  # 黄
    "#4BC0C0",  # 青
    "#9966FF",  # 紫
    "#FF9F40",  # 橙
    "#C9CBCF",  # 灰
    "#7CFC00",  # 绿
]

BAR_COLORS = [
    "rgba(54, 162, 235, 0.8)",  # 蓝
    "rgba(255, 99, 132, 0.8)",  # 红
    "rgba(255, 206, 86, 0.8)",  # 黄
    "rgba(75, 192, 192, 0.8)",  # 青
    "rgba(153, 102, 255, 0.8)",  # 紫
]


def create_pie_chart(data: Dict[str, int], label: str = "分布") -> ChartData:
    """创建饼图数据"""
    labels = list(data.keys())
    values = [float(v) for v in data.values()]
    # 循环使用颜色，确保颜色数量与数据数量一致
    colors = [PIE_COLORS[i % len(PIE_COLORS)] for i in range(len(labels))]
    
    return ChartData(
        labels=labels,
        datasets=[
            ChartDataset(
                label=label,
                data=values,
                backgroundColor=colors,
                borderColor=["#fff"] * len(labels),
                borderWidth=2,
            )
        ],
    )


def create_bar_chart(
    data: Dict[str, int],
    label: str = "数量",
    color_index: int = 0,
) -> ChartData:
    """创建条形图数据"""
    labels = list(data.keys())
    values = [float(v) for v in data.values()]
    color = BAR_COLORS[color_index % len(BAR_COLORS)]
    
    return ChartData(
        labels=labels,
        datasets=[
            ChartDataset(
                label=label,
                data=values,
                backgroundColor=[color] * len(labels),
                borderColor=[color.replace("0.8", "1")] * len(labels),
                borderWidth=1,
            )
        ],
    )


def create_horizontal_bar_chart(
    data: List[tuple],  # [(label, value), ...]
    label: str = "大小",
    color_index: int = 0,
) -> ChartData:
    """创建水平条形图数据 (用于目录排行)"""
    labels = [item[0] for item in data]
    values = [float(item[1]) for item in data]
    color = BAR_COLORS[color_index % len(BAR_COLORS)]
    
    return ChartData(
        labels=labels,
        datasets=[
            ChartDataset(
                label=label,
                data=values,
                backgroundColor=[color] * len(labels),
                borderColor=[color.replace("0.8", "1")] * len(labels),
                borderWidth=1,
            )
        ],
    )
