"""定时任务模型

定义定时任务相关的数据结构。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Optional


@dataclass
class ScheduleConfig:
    """定时任务配置"""
    
    enabled: bool = False  # 是否启用
    cron_expression: str = "0 3 * * *"  # cron 表达式 (默认每天凌晨3点)
    task_type: Literal["scan", "clean", "scan_and_clean"] = "scan"  # 任务类型
    scan_target: Literal["115", "emby", "all"] = "all"  # 扫描目标
    auto_clean: bool = False  # 是否自动清理
    clean_mode: Literal["move", "trash", "delete"] = "trash"  # 清理方式
    notify_on_complete: bool = True  # 完成后通知
    notify_on_error: bool = True  # 出错时通知
    
    def to_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "cron_expression": self.cron_expression,
            "task_type": self.task_type,
            "scan_target": self.scan_target,
            "auto_clean": self.auto_clean,
            "clean_mode": self.clean_mode,
            "notify_on_complete": self.notify_on_complete,
            "notify_on_error": self.notify_on_error,
        }
    
    @classmethod
    def from_dict(cls, d: dict) -> "ScheduleConfig":
        return cls(
            enabled=d.get("enabled", False),
            cron_expression=d.get("cron_expression", "0 3 * * *"),
            task_type=d.get("task_type", "scan"),
            scan_target=d.get("scan_target", "all"),
            auto_clean=d.get("auto_clean", False),
            clean_mode=d.get("clean_mode", "trash"),
            notify_on_complete=d.get("notify_on_complete", True),
            notify_on_error=d.get("notify_on_error", True),
        )
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_json(cls, s: str) -> "ScheduleConfig":
        return cls.from_dict(json.loads(s))


@dataclass
class ScheduleStatus:
    """定时任务状态"""
    
    enabled: bool = False
    last_run_at: Optional[str] = None  # 上次运行时间
    next_run_at: Optional[str] = None  # 下次运行时间
    last_run_status: Literal["success", "failed", "running", "never"] = "never"
    last_run_duration: float = 0.0  # 上次运行耗时 (秒)
    last_run_result: str = ""  # 上次运行结果摘要
    
    def to_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "last_run_at": self.last_run_at,
            "next_run_at": self.next_run_at,
            "last_run_status": self.last_run_status,
            "last_run_duration": self.last_run_duration,
            "last_run_result": self.last_run_result,
        }
    
    @classmethod
    def from_dict(cls, d: dict) -> "ScheduleStatus":
        return cls(
            enabled=d.get("enabled", False),
            last_run_at=d.get("last_run_at"),
            next_run_at=d.get("next_run_at"),
            last_run_status=d.get("last_run_status", "never"),
            last_run_duration=d.get("last_run_duration", 0.0),
            last_run_result=d.get("last_run_result", ""),
        )
    
    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_json(cls, s: str) -> "ScheduleStatus":
        return cls.from_dict(json.loads(s))
