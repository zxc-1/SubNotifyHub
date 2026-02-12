"""定时任务管理器

实现定时扫描和清理任务的调度功能。

Validates: Requirements 17.1, 17.2, 17.3, 17.4, 17.5, 17.6, 17.7
"""

from __future__ import annotations
from core.task_registry import create_task_logged

import asyncio
import uuid
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from core.time_utils import parse_iso_datetime_utc
from typing import Any, Callable, Dict, List, Literal, Optional

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


@dataclass
class ScheduleConfig:
    """定时任务配置"""
    enabled: bool = False
    schedule_type: Literal["cron", "interval"] = "interval"
    cron_expression: Optional[str] = None  # cron 表达式，如 "0 2 * * *"
    interval_hours: int = 24  # 间隔小时数
    scan_target: Literal["115", "emby", "all"] = "all"
    use_incremental: bool = True  # 使用增量扫描
    auto_clean: bool = False  # 自动清理（谨慎使用）
    clean_mode: Literal["move", "trash", "delete"] = "trash"
    notify_on_complete: bool = True  # 完成后发送通知
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScheduleConfig":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class ScheduleStatus:
    """定时任务状态"""
    enabled: bool = False
    running: bool = False
    last_run_time: Optional[str] = None  # ISO 8601
    last_run_task_id: Optional[str] = None
    last_run_result: Optional[str] = None  # "success", "failed", "cancelled"
    next_run_time: Optional[str] = None  # ISO 8601
    total_runs: int = 0
    successful_runs: int = 0
    failed_runs: int = 0
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScheduleStatus":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class CronParser:
    """简单的 Cron 表达式解析器
    
    支持标准 5 字段格式：分 时 日 月 周
    支持的语法：
    - 数字：0-59
    - 星号：* 表示任意值
    - 逗号：1,2,3 表示多个值
    - 连字符：1-5 表示范围
    - 斜杠：*/5 表示步进
    """
    
    FIELD_RANGES = [
        (0, 59),   # 分钟
        (0, 23),   # 小时
        (1, 31),   # 日
        (1, 12),   # 月
        (0, 6),    # 周（0=周日）
    ]
    
    @classmethod
    def parse(cls, expression: str) -> Optional[List[set]]:
        """解析 cron 表达式
        
        Args:
            expression: cron 表达式
            
        Returns:
            5 个集合的列表，每个集合包含该字段的有效值
            解析失败返回 None
        """
        if not expression:
            return None
        
        parts = expression.strip().split()
        if len(parts) != 5:
            return None
        
        result = []
        for i, part in enumerate(parts):
            min_val, max_val = cls.FIELD_RANGES[i]
            values = cls._parse_field(part, min_val, max_val)
            if values is None:
                return None
            result.append(values)
        
        return result
    
    @classmethod
    def _parse_field(cls, field: str, min_val: int, max_val: int) -> Optional[set]:
        """解析单个字段"""
        values = set()
        
        for part in field.split(","):
            # 处理步进
            step = 1
            if "/" in part:
                part, step_str = part.split("/", 1)
                try:
                    step = int(step_str)
                    if step < 1:
                        return None
                except ValueError:
                    return None
            
            # 处理范围或星号
            if part == "*":
                start, end = min_val, max_val
            elif "-" in part:
                try:
                    start_str, end_str = part.split("-", 1)
                    start, end = int(start_str), int(end_str)
                    if start < min_val or end > max_val or start > end:
                        return None
                except ValueError:
                    return None
            else:
                try:
                    val = int(part)
                    if val < min_val or val > max_val:
                        return None
                    start, end = val, val
                except ValueError:
                    return None
            
            # 添加值
            for v in range(start, end + 1, step):
                values.add(v)
        
        return values if values else None
    
    @classmethod
    def is_valid(cls, expression: str) -> bool:
        """检查 cron 表达式是否有效"""
        return cls.parse(expression) is not None
    
    @classmethod
    def get_next_run_time(
        cls,
        expression: str,
        from_time: Optional[datetime] = None,
    ) -> Optional[datetime]:
        """计算下次执行时间
        
        Args:
            expression: cron 表达式
            from_time: 起始时间（默认当前时间）
            
        Returns:
            下次执行时间，无效表达式返回 None
        """
        parsed = cls.parse(expression)
        if parsed is None:
            return None
        
        minutes, hours, days, months, weekdays = parsed
        
        if from_time is None:
            from_time = datetime.now(timezone.utc)
        
        # 从下一分钟开始搜索
        current = from_time.replace(second=0, microsecond=0) + timedelta(minutes=1)
        
        # 最多搜索一年
        max_iterations = 366 * 24 * 60
        for _ in range(max_iterations):
            # Python weekday: 0=周一, cron weekday: 0=周日
            cron_weekday = (current.weekday() + 1) % 7
            
            if (
                current.minute in minutes
                and current.hour in hours
                and current.day in days
                and current.month in months
                and cron_weekday in weekdays
            ):
                return current
            current += timedelta(minutes=1)
        
        return None
    
    @classmethod
    def matches(cls, expression: str, dt: datetime) -> bool:
        """检查时间是否匹配 cron 表达式
        
        Args:
            expression: cron 表达式
            dt: 要检查的时间
            
        Returns:
            是否匹配
        """
        parsed = cls.parse(expression)
        if parsed is None:
            return False
        
        minutes, hours, days, months, weekdays = parsed
        
        # Python weekday: 0=周一, cron weekday: 0=周日
        cron_weekday = (dt.weekday() + 1) % 7
        
        return (
            dt.minute in minutes
            and dt.hour in hours
            and dt.day in days
            and dt.month in months
            and cron_weekday in weekdays
        )


class DedupScheduler:
    """重复检测定时任务调度器
    
    功能：
    - 支持 cron 表达式和间隔时间两种调度方式
    - 支持启用/禁用定时任务
    - 支持手动触发任务
    - 支持查看任务状态和下次执行时间
    - 自动使用增量扫描模式
    - 完成后发送 Telegram 通知
    """
    
    def __init__(
        self,
        scan_callback: Optional[Callable[..., Any]] = None,
        clean_callback: Optional[Callable[..., Any]] = None,
        notify_callback: Optional[Callable[..., Any]] = None,
    ):
        """初始化调度器
        
        Args:
            scan_callback: 扫描回调函数
            clean_callback: 清理回调函数
            notify_callback: 通知回调函数
        """
        self._scan_callback = scan_callback
        self._clean_callback = clean_callback
        self._notify_callback = notify_callback
        
        self._running_task: Optional[asyncio.Task] = None
        self._config = ScheduleConfig()
        self._status = ScheduleStatus()
        self._scheduler_task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()
    
    def get_config(self) -> ScheduleConfig:
        """获取当前配置"""
        return self._config
    
    def get_status(self) -> ScheduleStatus:
        """获取当前状态"""
        # 更新下次执行时间
        self._update_next_run_time()
        return self._status
    
    def update_config(self, config: ScheduleConfig) -> bool:
        """更新配置
        
        Args:
            config: 新配置
            
        Returns:
            是否成功
        """
        # 验证 cron 表达式
        if config.schedule_type == "cron" and config.cron_expression:
            if not CronParser.is_valid(config.cron_expression):
                return False
        
        # 验证间隔时间
        if config.schedule_type == "interval" and config.interval_hours < 1:
            return False
        
        self._config = config
        self._status.enabled = config.enabled
        
        # 更新下次执行时间
        self._update_next_run_time()
        
        return True
    
    def _update_next_run_time(self) -> None:
        """更新下次执行时间"""
        if not self._config.enabled:
            self._status.next_run_time = None
            return

        now = datetime.now(timezone.utc)

        # Cron 模式
        if self._config.schedule_type == "cron" and self._config.cron_expression:
            next_time = CronParser.get_next_run_time(self._config.cron_expression, now)
            self._status.next_run_time = next_time.isoformat() if next_time else None
            return

        # 间隔模式
        if not self._status.last_run_time:
            # 从未执行过：尽快执行一次（给 1 分钟缓冲，避免紧循环）
            self._status.next_run_time = (now + timedelta(minutes=1)).isoformat()
            return

        last_run = parse_iso_datetime_utc(self._status.last_run_time)
        if last_run is None:
            # 状态损坏/旧数据：视为未执行过
            self._status.next_run_time = (now + timedelta(minutes=1)).isoformat()
            return

        next_time = last_run + timedelta(hours=self._config.interval_hours)
        if next_time <= now:
            next_time = now + timedelta(minutes=1)

        self._status.next_run_time = next_time.isoformat()

    def _start_scheduler(self) -> None:
        """启动调度器"""
        if self._scheduler_task and not self._scheduler_task.done():
            return
        
        self._stop_event.clear()
        self._scheduler_task = create_task_logged(self._scheduler_loop(), name="dedup_scheduler_loop", log=biz)
    
    def _stop_scheduler(self) -> None:
        """停止调度器"""
        self._stop_event.set()
        if self._scheduler_task and not self._scheduler_task.done():
            self._scheduler_task.cancel()
    
    async def _scheduler_loop(self) -> None:
        """调度器主循环"""
        while not self._stop_event.is_set():
            try:
                # 检查是否到达执行时间
                if self._should_run():
                    await self._execute_scheduled_task()
                
                # 等待一分钟
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=60.0,
                )
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            except Exception as e:
                biz.detail(f"⚠️ 调度器循环异常: {e}")
                await asyncio.sleep(60)
    
    def _should_run(self) -> bool:
        """检查是否应该执行任务"""
        if not self._config.enabled:
            return False

        if self._status.running:
            return False

        now = datetime.now(timezone.utc)

        if self._config.schedule_type == "cron" and self._config.cron_expression:
            return CronParser.matches(self._config.cron_expression, now)

        # 间隔模式
        if not self._status.last_run_time:
            return True

        last_run = parse_iso_datetime_utc(self._status.last_run_time)
        if last_run is None:
            # 状态异常：允许执行一次，避免永久卡死
            return True

        return now >= last_run + timedelta(hours=self._config.interval_hours)
    async def _execute_scheduled_task(self) -> None:
        """执行定时任务"""
        self._status.running = True
        self._status.total_runs += 1
        
        task_id = None
        result = "failed"
        
        try:
            biz.detail("🕐 开始执行定时扫描任务")
            
            # 执行扫描
            if self._scan_callback:
                task_id = await self._scan_callback(
                    target=self._config.scan_target,
                    incremental=self._config.use_incremental,
                )
                self._status.last_run_task_id = task_id
            
            # 如果启用自动清理
            if self._config.auto_clean and self._clean_callback:
                biz.detail("🧹 执行自动清理")
                await self._clean_callback(
                    task_id=task_id,
                    mode=self._config.clean_mode,
                )
            
            result = "success"
            self._status.successful_runs += 1
            biz.detail("✅ 定时任务执行成功")
            
        except Exception as e:
            result = "failed"
            self._status.failed_runs += 1
            biz.detail(f"❌ 定时任务执行失败: {e}")
        
        finally:
            self._status.running = False
            self._status.last_run_time = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            self._status.last_run_result = result
            self._update_next_run_time()
            
            # 发送通知
            if self._config.notify_on_complete and self._notify_callback:
                try:
                    await self._notify_callback(
                        task_id=task_id,
                        result=result,
                    )
                except Exception as e:
                    biz.detail(f"⚠️ 发送通知失败: {e}")
    
    async def trigger_now(self) -> Optional[str]:
        """手动触发任务
        
        Returns:
            任务 ID，如果正在运行返回 None
        """
        if self._status.running:
            return None
        
        # 创建后台任务执行
        self._running_task = create_task_logged(self._execute_scheduled_task(), name="dedup_manual_run", log=biz)
        
        # 返回一个临时 ID
        return f"manual-{uuid.uuid4().hex[:12]}"
    
    def is_running(self) -> bool:
        """检查是否正在运行"""
        return self._status.running
    
    async def start(self) -> None:
        """启动调度器（如果已启用）"""
        if self._config.enabled:
            self._start_scheduler()
    
    async def stop(self) -> None:
        """停止调度器"""
        # 先请求停止并取消调度循环
        self._stop_scheduler()

        # 等待调度循环退出（如果正在 await 任务，取消会向下传播）
        if self._scheduler_task and not self._scheduler_task.done():
            try:
                await self._scheduler_task
            except asyncio.CancelledError:
                pass

        # 取消手动触发的后台任务（trigger_now 创建的 task）
        if self._running_task and not self._running_task.done():
            self._running_task.cancel()
            try:
                await self._running_task
            except asyncio.CancelledError:
                pass
        self._running_task = None


# 全局单例
_scheduler: Optional[DedupScheduler] = None


def get_scheduler(
    scan_callback: Optional[Callable[..., Any]] = None,
    clean_callback: Optional[Callable[..., Any]] = None,
    notify_callback: Optional[Callable[..., Any]] = None,
) -> DedupScheduler:
    """获取全局调度器实例"""
    global _scheduler
    if _scheduler is None:
        _scheduler = DedupScheduler(
            scan_callback=scan_callback,
            clean_callback=clean_callback,
            notify_callback=notify_callback,
        )
    return _scheduler
