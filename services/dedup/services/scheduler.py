"""定时任务管理器

实现定时扫描和清理任务的调度功能。

Validates: Requirements 17.1, 17.2, 17.3, 17.4, 17.5, 17.6, 17.7
"""

from __future__ import annotations

import asyncio
import uuid
import weakref
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Literal, Optional

from croniter import CroniterBadCronError, croniter

from core.logging import get_biz_logger
from core.suppress import suppress
from core.task_registry import create_task_logged
from core.time_utils import parse_iso_datetime_utc
from services.dedup.services.errors import ConfigPersistenceError, ScheduleConfigLoadError

biz = get_biz_logger(__name__)

# Batch 9 / H1b: ConfigStore KV 键
_SCHEDULE_STATE_KEY = "schedule_state"
_SCHEDULE_CONFIG_KEY = "schedule_config"
_SCHEDULE_STATUS_KEY = "schedule_status"
_SCHEDULE_SCAN_POLL_SECONDS = 2.0
_TERMINAL_SCAN_STATUSES = {"completed", "failed", "cancelled"}


def _scheduler_now() -> datetime:
    """调度器内部统一使用本地 naive 时间，避免 aware/naive 混用。"""
    return datetime.now().replace(microsecond=0)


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


def _clone_config(config: ScheduleConfig) -> ScheduleConfig:
    return ScheduleConfig.from_dict(config.to_dict())


def _clone_status(status: ScheduleStatus) -> ScheduleStatus:
    return ScheduleStatus.from_dict(status.to_dict())


class CronParser:
    """Cron 表达式解析器 (基于 croniter, 强制 5 字段标准 cron 语义)

    业务约束：
    - 严格 5 字段格式: 分 时 日 月 周 (croniter 默认接受 6/7 字段, 这里拒绝以保持
      与前端 ``static/admin_dedup/src/utils/cron.js`` 的契约对齐)
    - weekday 范围 0-6 (0=周日, 6=周六; croniter 接受 7=周日, 这里拒绝)
    - 其余字段范围由 croniter 校验 (minute 0-59, hour 0-23, day 1-31, month 1-12)
    """

    @staticmethod
    def _validate_strict_fields(expression: str) -> bool:
        """字段数和 weekday 上限的业务约束校验 (croniter 之外的额外限制)。"""
        if not expression or not isinstance(expression, str):
            return False
        parts = expression.strip().split()
        if len(parts) != 5:
            return False
        # weekday 字段拒绝 7 (croniter 接受 7=周日, 我们要求 0-6)
        weekday = parts[4]
        for token in weekday.replace(",", " ").split():
            body = token.split("/", 1)[0]  # 去掉步进部分
            if body in ("*", ""):
                continue
            for piece in body.split("-"):
                try:
                    if int(piece) > 6:
                        return False
                except ValueError:
                    return False
        return True

    @classmethod
    def is_valid(cls, expression: str) -> bool:
        """检查 cron 表达式是否有效"""
        if not cls._validate_strict_fields(expression):
            return False
        try:
            croniter(expression)
            return True
        except (CroniterBadCronError, ValueError, KeyError):
            return False

    @classmethod
    def get_next_run_time(
        cls,
        expression: str,
        from_time: Optional[datetime] = None,
    ) -> Optional[datetime]:
        """计算下次执行时间

        Args:
            expression: cron 表达式
            from_time: 起始时间（默认当前时间, 本地 naive）

        Returns:
            下次执行时间, 无效表达式返回 None
        """
        if not cls.is_valid(expression):
            return None
        if from_time is None:
            from_time = _scheduler_now()
        try:
            return croniter(expression, from_time).get_next(datetime)
        except (CroniterBadCronError, ValueError):
            return None

    @classmethod
    def matches(cls, expression: str, dt: datetime) -> bool:
        """检查给定时间是否匹配 cron 表达式"""
        if not cls.is_valid(expression):
            return False
        try:
            return bool(croniter.match(expression, dt))
        except (CroniterBadCronError, ValueError):
            return False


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
        config_store: Any = None,
    ):
        """初始化调度器

        Args:
            scan_callback: 扫描回调函数
            clean_callback: 清理回调函数
            notify_callback: 通知回调函数
            config_store: 持久化后端 (Batch 9 / H1b); 实现
                ``get_json(key) -> dict | None`` 与 ``set_json(key, dict)``。
                为空时仅使用内存态 (典型场景: 单测或回退模式)。
        """
        self._scan_callback = scan_callback
        self._clean_callback = clean_callback
        self._notify_callback = notify_callback
        self._config_store = config_store

        self._running_task: Optional[asyncio.Task] = None
        self._config = ScheduleConfig()
        self._status = ScheduleStatus()
        self._loaded = False  # ConfigStore 是否已 lazy 读过一次
        self._scheduler_task: Optional[asyncio.Task] = None
        self._stop_events: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Event]" = weakref.WeakKeyDictionary()

    def _get_stop_event(self) -> asyncio.Event:
        loop = asyncio.get_running_loop()
        stop_event = self._stop_events.get(loop)
        if stop_event is None:
            stop_event = asyncio.Event()
            self._stop_events[loop] = stop_event
        return stop_event

    def configure_callbacks(
        self,
        *,
        scan_callback: Optional[Callable[..., Any]] = None,
        clean_callback: Optional[Callable[..., Any]] = None,
        notify_callback: Optional[Callable[..., Any]] = None,
    ) -> None:
        """Update runtime callbacks without replacing persisted scheduler state."""
        if scan_callback is not None:
            self._scan_callback = scan_callback
        if clean_callback is not None:
            self._clean_callback = clean_callback
        if notify_callback is not None:
            self._notify_callback = notify_callback

    async def _load_from_store(self) -> None:
        """从 ConfigStore 加载 config + status (仅首次 get_config/get_status 时调用)。

        优先读取 Batch E 单文档 ``schedule_state``；不存在时兼容读取 Batch 9
        的 ``schedule_config`` / ``schedule_status`` 双 key 并迁移回单文档。
        """
        if self._loaded or not self._config_store:
            self._loaded = True
            return
        loaded_legacy = False
        try:
            state_data = await self._config_store.get_json(_SCHEDULE_STATE_KEY)
            if state_data:
                cfg_data = state_data.get("config")
                status_data = state_data.get("status")
                if isinstance(cfg_data, dict):
                    self._config = ScheduleConfig.from_dict(cfg_data)
                    self._status.enabled = self._config.enabled
                if isinstance(status_data, dict):
                    self._status = ScheduleStatus.from_dict(status_data)
                    self._status.enabled = self._config.enabled
                    self._status.running = False
                self._loaded = True
                return
        except Exception as exc:
            suppress(site="services/dedup/scheduler:_load_state", exc=exc, fallback=None)
            raise ScheduleConfigLoadError("schedule state was not loaded") from exc

        try:
            cfg_data = await self._config_store.get_json(_SCHEDULE_CONFIG_KEY)
            if cfg_data:
                self._config = ScheduleConfig.from_dict(cfg_data)
                self._status.enabled = self._config.enabled
                loaded_legacy = True
        except Exception as exc:
            suppress(site="services/dedup/scheduler:_load_legacy_config", exc=exc, fallback=None)
            raise ScheduleConfigLoadError("schedule config was not loaded") from exc
        try:
            status_data = await self._config_store.get_json(_SCHEDULE_STATUS_KEY)
            if status_data:
                self._status = ScheduleStatus.from_dict(status_data)
                self._status.enabled = self._config.enabled
                self._status.running = False
                loaded_legacy = True
        except Exception as exc:
            suppress(site="services/dedup/scheduler:_load_legacy_status", exc=exc, fallback=None)
            raise ScheduleConfigLoadError("schedule status was not loaded") from exc
        self._loaded = True
        if loaded_legacy:
            try:
                await self._persist_state()
            except ConfigPersistenceError:
                pass

    def _state_payload(self) -> Dict[str, Any]:
        return {
            "version": 1,
            "config": self._config.to_dict(),
            "status": self._status.to_dict(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

    async def _persist_state(self) -> None:
        """持久化当前 ScheduleConfig + ScheduleStatus 到单个 ConfigStore key."""
        if not self._config_store:
            return
        try:
            await self._config_store.set_json(_SCHEDULE_STATE_KEY, self._state_payload())
        except Exception as exc:
            suppress(site="services/dedup/scheduler:_persist_state", exc=exc, fallback=None)
            raise ConfigPersistenceError("schedule state was not persisted") from exc

    async def get_config(self) -> ScheduleConfig:
        """获取当前配置 (首次调用会从 ConfigStore lazy 加载)。"""
        await self._load_from_store()
        return _clone_config(self._config)

    async def get_status(self) -> ScheduleStatus:
        """获取当前状态 (首次调用会从 ConfigStore lazy 加载)。"""
        await self._load_from_store()
        # 更新下次执行时间
        self._update_next_run_time()
        return _clone_status(self._status)

    async def update_config(self, config: ScheduleConfig) -> bool:
        """更新配置

        Args:
            config: 新配置

        Returns:
            是否成功 (cron / interval 校验通过)
        """
        # 验证 cron 表达式
        if config.schedule_type == "cron":
            if config.enabled and not str(config.cron_expression or "").strip():
                return False
            if config.cron_expression and not CronParser.is_valid(config.cron_expression):
                return False

        # 验证间隔时间
        if config.schedule_type == "interval" and config.interval_hours < 1:
            return False

        old_loaded = self._loaded
        old_config = self._config
        old_status = ScheduleStatus.from_dict(self._status.to_dict())

        # 内存态临时更新, 便于复用 next_run_time 计算；持久化失败会回滚。
        self._loaded = True
        self._config = _clone_config(config)
        self._status.enabled = config.enabled

        # 更新下次执行时间
        self._update_next_run_time()

        try:
            await self._persist_state()
        except ConfigPersistenceError:
            self._loaded = old_loaded
            self._config = old_config
            self._status = old_status
            raise

        if config.enabled:
            self._start_scheduler()
        else:
            self._stop_scheduler()

        return True

    def _update_next_run_time(self) -> None:
        """更新下次执行时间"""
        if not self._config.enabled:
            self._status.next_run_time = None
            return

        now = _scheduler_now()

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

        self._get_stop_event().clear()
        self._scheduler_task = create_task_logged(self._scheduler_loop(), name="dedup_scheduler_loop", log=biz)

    def _stop_scheduler(self) -> None:
        """停止调度器"""
        self._get_stop_event().set()
        if self._scheduler_task and not self._scheduler_task.done():
            self._scheduler_task.cancel()

    async def _scheduler_loop(self) -> None:
        """调度器主循环"""
        stop_event = self._get_stop_event()
        while not stop_event.is_set():
            try:
                # 检查是否到达执行时间
                if self._should_run():
                    await self._execute_scheduled_task()

                # 等待一分钟
                await asyncio.wait_for(
                    stop_event.wait(),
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

        now = _scheduler_now()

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
            if self._scan_callback is None:
                raise RuntimeError("dedup scheduler scan callback is not configured")
            task_id = await self._scan_callback(
                target=self._config.scan_target,
                incremental=self._config.use_incremental,
            )
            if not task_id:
                raise RuntimeError("dedup scheduler scan callback did not return a task_id")
            self._status.last_run_task_id = str(task_id)

            # 如果启用自动清理
            if self._config.auto_clean:
                if self._clean_callback is None:
                    raise RuntimeError("dedup scheduler clean callback is not configured")
                biz.detail("🧹 执行自动清理")
                await self._clean_callback(
                    task_id=str(task_id),
                    mode=self._config.clean_mode,
                )

            result = "success"
            biz.detail("✅ 定时任务执行成功")

        except Exception as e:
            result = "failed"
            biz.detail(f"❌ 定时任务执行失败: {e}")

        finally:
            # 通知发送属于本次调度交付的一部分；如果扫描/清理成功但通知失败，
            # 本次 run 也应标记为 failed，避免状态页把用户不可见的交付失败记成成功。
            if self._config.notify_on_complete and self._notify_callback:
                try:
                    await self._notify_callback(
                        task_id=task_id,
                        result=result,
                    )
                except Exception as e:
                    result = "failed"
                    biz.detail(f"⚠️ 发送通知失败: {e}")

            if result == "success":
                self._status.successful_runs += 1
            else:
                self._status.failed_runs += 1

            self._status.running = False
            self._status.last_run_time = _scheduler_now().isoformat()
            self._status.last_run_result = result
            self._update_next_run_time()

            # 持久化状态变更 (Batch 9 / H1b): 进程重启后 last_run_time/total_runs 等
            # 计数器仍可恢复, 避免间隔模式重启即立刻补跑。
            try:
                await self._persist_state()
            except ConfigPersistenceError:
                pass

    async def trigger_now(self) -> Optional[str]:
        """手动触发任务

        Returns:
            任务 ID，如果正在运行返回 None
        """
        await self._load_from_store()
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
        await self._load_from_store()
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
    """获取全局调度器实例。

    自动注入 :class:`ConfigStore` 作为持久化后端 (Batch 9 / H1b), 使
    ``ScheduleConfig`` 与 ``ScheduleStatus`` 在进程重启后仍可恢复。
    与 :func:`get_ingest_monitor` 一致, ConfigStore 初始化失败时回退为
    内存模式, 不影响调度本身。
    """
    global _scheduler
    effective_scan_callback = scan_callback or _default_scan_callback
    effective_clean_callback = clean_callback or _default_clean_callback
    effective_notify_callback = notify_callback or _default_notify_callback
    if _scheduler is None:
        try:
            from ..stores.config_store import get_config_store

            config_store = get_config_store()
        except Exception:
            # 回退到无持久化模式 (典型场景: 测试 / ConfigStore 初始化失败)
            config_store = None
        _scheduler = DedupScheduler(
            scan_callback=effective_scan_callback,
            clean_callback=effective_clean_callback,
            notify_callback=effective_notify_callback,
            config_store=config_store,
        )
    else:
        _scheduler.configure_callbacks(
            scan_callback=scan_callback,
            clean_callback=clean_callback,
            notify_callback=notify_callback,
        )
    return _scheduler


async def _default_scan_callback(*, target: str, incremental: bool) -> str:
    """Start the real MediaScanner task and wait until it reaches a terminal state."""
    from services.dedup.models.scan import ScanOptions
    from services.dedup.services.scanner import get_media_scanner

    scanner = get_media_scanner()
    task_id = await scanner.start_scan(ScanOptions(target=target, incremental=incremental))
    while True:
        status = await scanner.get_task_status(task_id)
        if status is None:
            raise RuntimeError(f"scheduled scan task disappeared: {task_id}")
        if status.status in _TERMINAL_SCAN_STATUSES:
            if status.status == "completed":
                return task_id
            raise RuntimeError(f"scheduled scan {status.status}: {status.error_message or task_id}")
        await asyncio.sleep(_SCHEDULE_SCAN_POLL_SECONDS)


async def _default_clean_callback(*, task_id: str, mode: str) -> None:
    """Clean non-recommended files through the provenance-aware plan ledger."""
    from services.dedup.models.clean_plan import CleanRequest
    from services.dedup.services.batch_ops import get_batch_ops_service
    from services.dedup.services.clean_executor import get_clean_executor
    from services.dedup.services.clean_plan_service import get_clean_plan_service
    from services.dedup.services.scanner import get_media_scanner

    scanner = get_media_scanner()
    groups = await scanner.get_duplicate_groups(task_id)
    if groups is None:
        raise RuntimeError(f"scheduled clean cannot find scan results: {task_id}")
    clean_mode = str(mode or "trash")
    if clean_mode not in {"move", "trash"}:
        raise RuntimeError(f"scheduled clean mode is unsupported: {clean_mode}")

    target_dir: str | None = None
    if clean_mode == "move":
        from services.dedup.stores.config_store import get_config_store

        config = await get_config_store().get_config()
        raw_target_dir = getattr(config, "clean_target_dir", None)
        normalized_target_dir = str(raw_target_dir).strip() if raw_target_dir is not None else ""
        if not normalized_target_dir:
            raise RuntimeError("scheduled clean move target_dir must be a numeric cid")
        try:
            int(normalized_target_dir)
        except (TypeError, ValueError) as exc:
            raise RuntimeError("scheduled clean move target_dir must be a numeric cid") from exc
        target_dir = normalized_target_dir

    # Group selection remains a read-only concern of BatchOpsService. The
    # destructive operation must be frozen by the same plan/executor used by
    # the interactive UI, otherwise a scheduled run could bypass provenance.
    selection = get_batch_ops_service().select_all_non_recommended(groups)
    selected_files = tuple(getattr(selection, "selected_files", ()) or ())
    file_ids = tuple(str(getattr(file, "file_id", "") or "").strip() for file in selected_files)
    file_ids = tuple(file_id for file_id in file_ids if file_id)
    if not file_ids:
        return

    plan_service = get_clean_plan_service()
    executor = get_clean_executor()
    if plan_service is None or executor is None:
        raise RuntimeError("dedup scheduled clean runtime is not configured")

    plan = await plan_service.preview(
        CleanRequest(
            file_ids=file_ids,
            action=clean_mode,
            target_dir=target_dir,
            local_action="quarantine",
            task_id=str(task_id),
        )
    )
    blocked_items = tuple(item for item in getattr(plan, "items", ()) if not bool(getattr(item, "allowed", False)))
    if blocked_items:
        blocked_ids = ", ".join(str(getattr(item, "file_id", "")) for item in blocked_items)
        raise RuntimeError(f"scheduled clean plan contains blocked files: {blocked_ids}")

    result = await executor.execute(plan.plan_id)
    failed_count = int(getattr(result, "failed_count", 0) or 0)
    success_count = int(getattr(result, "success_count", 0) or 0)
    status = str(getattr(result, "status", "") or "")
    if status != "completed" or failed_count > 0 or success_count < len(file_ids):
        raise RuntimeError(f"scheduled clean failed: status={status or 'unknown'} success={success_count} failed={failed_count}")


async def _default_notify_callback(*, task_id: str | None, result: str) -> None:
    """Send the existing dedup notification for scheduled scan completion/failure."""
    from services.dedup.services.notifier import get_dedup_notifier
    from services.dedup.services.scanner import get_media_scanner

    notifier = get_dedup_notifier()
    scanner = get_media_scanner()
    status = await scanner.get_task_status(task_id) if task_id else None
    if result == "success" and status is None:
        return
    if status is not None and result == "success":
        sent = await notifier.notify_scan_complete(status)
        if not sent:
            get_config = getattr(notifier, "get_config", None)
            if callable(get_config):
                config = await get_config()
                is_quiet_hours = getattr(notifier, "_is_quiet_hours", None)
                if not config.enabled or not config.on_scan_complete or (callable(is_quiet_hours) and is_quiet_hours(config)):
                    return
            raise RuntimeError("dedup schedule notification failed: scan_complete")
        return
    message = status.error_message if status is not None and status.error_message else result
    sent = await notifier.notify_error("dedup.schedule", message)
    if not sent:
        raise RuntimeError("dedup schedule notification failed: error")


def reset_scheduler() -> None:
    """重置单例 (仅用于测试)。"""
    global _scheduler
    _scheduler = None
