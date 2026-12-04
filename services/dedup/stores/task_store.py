"""扫描任务存储

实现任务状态的内存存储，支持任务创建、更新、查询、删除。
使用 asyncio.Lock 保证线程安全。
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Collection
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Dict, List, Literal, Optional

from core.time_utils import parse_iso_datetime_utc, utc_now_iso_z

from ..models import DuplicateGroup, ScanTaskStatus


def _clone_group(group: DuplicateGroup) -> DuplicateGroup:
    return DuplicateGroup.from_dict(group.to_dict())


def _clone_groups(groups: List[DuplicateGroup]) -> List[DuplicateGroup]:
    return [_clone_group(group) for group in groups]


def _settings_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in {"1", "true", "yes", "on"}:
            return True
        if raw in {"0", "false", "no", "off", ""}:
            return False
    return default


class TaskStore:
    """扫描任务存储"""

    def __init__(self) -> None:
        self._tasks: Dict[str, ScanTaskStatus] = {}
        self._results: Dict[str, List[DuplicateGroup]] = {}
        self._lock = RLock()
        # 任务状态变更回调（实时推送注入点）。由工厂层注入，签名 (task_id, snapshot_dict)。
        # 默认 None：不推送。所有 start/complete/fail/cancel 都经由 update_task 收口，故只需在此一处触发。
        self.on_task_change: Callable[[str, dict[str, Any]], None] | None = None

    async def create_task(
        self,
        scan_target: str = "all",
        scan_paths: Optional[List[str]] = None,
    ) -> ScanTaskStatus:
        """创建新的扫描任务

        Args:
            scan_target: 扫描目标 ("115", "emby", "all")
            scan_paths: 指定扫描路径列表

        Returns:
            新创建的任务状态
        """
        with self._lock:
            task_id = str(uuid.uuid4())
            task = ScanTaskStatus(
                task_id=task_id,
                created_at=utc_now_iso_z(timespec="seconds"),
                status="pending",
                progress=0.0,
                scanned_count=0,
                total_count=0,
                current_path=None,
                duplicate_groups=0,
                duplicate_files=0,
                reclaimable_size=0,
                error_message=None,
                started_at=None,
                completed_at=None,
            )
            self._tasks[task_id] = task
            self._results[task_id] = []
            return task

    async def get_task(self, task_id: str) -> Optional[ScanTaskStatus]:
        """获取任务状态

        Args:
            task_id: 任务 ID

        Returns:
            任务状态，不存在返回 None
        """
        with self._lock:
            return self._tasks.get(task_id)

    async def update_task(
        self,
        task_id: str,
        status: Optional[Literal["pending", "running", "completed", "failed", "cancelled", "paused"]] = None,
        progress: Optional[float] = None,
        scanned_count: Optional[int] = None,
        total_count: Optional[int] = None,
        current_path: Optional[str] = None,
        duplicate_groups: Optional[int] = None,
        duplicate_files: Optional[int] = None,
        reclaimable_size: Optional[int] = None,
        error_message: Optional[str] = None,
        started_at: Optional[str] = None,
        completed_at: Optional[str] = None,
    ) -> Optional[ScanTaskStatus]:
        """更新任务状态

        Args:
            task_id: 任务 ID
            其他参数: 要更新的字段

        Returns:
            更新后的任务状态，不存在返回 None
        """
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return None

            _apply_task_updates(
                task,
                status=status,
                progress=progress,
                scanned_count=scanned_count,
                total_count=total_count,
                current_path=current_path,
                duplicate_groups=duplicate_groups,
                duplicate_files=duplicate_files,
                reclaimable_size=reclaimable_size,
                error_message=error_message,
                started_at=started_at,
                completed_at=completed_at,
            )

            # 锁内快照，保证推送的状态与存储一致；推送本身在锁外触发，避免回调阻塞其他任务。
            snapshot = task.to_dict()

        self._notify_task_change(task_id, snapshot)
        return task

    def _notify_task_change(self, task_id: str, snapshot: dict[str, Any]) -> None:
        """触发任务变更回调（锁外调用）。回调内部异常由回调自行吞掉，这里保持收口单一。"""
        cb = self.on_task_change
        if cb is not None:
            cb(task_id, snapshot)

    async def start_task(self, task_id: str) -> Optional[ScanTaskStatus]:
        """标记任务开始

        Args:
            task_id: 任务 ID

        Returns:
            更新后的任务状态
        """
        return await self.update_task(
            task_id,
            status="running",
            started_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        )

    async def complete_task(
        self,
        task_id: str,
        duplicate_groups: int,
        duplicate_files: int,
        reclaimable_size: int,
    ) -> Optional[ScanTaskStatus]:
        """标记任务完成

        Args:
            task_id: 任务 ID
            duplicate_groups: 重复组数量
            duplicate_files: 重复文件数量
            reclaimable_size: 可释放空间

        Returns:
            更新后的任务状态
        """
        return await self.update_task(
            task_id,
            status="completed",
            progress=100.0,
            duplicate_groups=duplicate_groups,
            duplicate_files=duplicate_files,
            reclaimable_size=reclaimable_size,
            completed_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        )

    async def fail_task(
        self,
        task_id: str,
        error_message: str,
    ) -> Optional[ScanTaskStatus]:
        """标记任务失败

        Args:
            task_id: 任务 ID
            error_message: 错误信息

        Returns:
            更新后的任务状态
        """
        return await self.update_task(
            task_id,
            status="failed",
            error_message=error_message,
            completed_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        )

    async def cancel_task(self, task_id: str) -> Optional[ScanTaskStatus]:
        """取消任务

        Args:
            task_id: 任务 ID

        Returns:
            更新后的任务状态
        """
        return await self.update_task(
            task_id,
            status="cancelled",
            completed_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        )

    async def delete_task(self, task_id: str) -> bool:
        """删除任务

        Args:
            task_id: 任务 ID

        Returns:
            是否删除成功
        """
        with self._lock:
            if task_id in self._tasks:
                del self._tasks[task_id]
                self._results.pop(task_id, None)
                return True
            return False

    async def list_tasks(
        self,
        status: str | Collection[str] | None = None,
        limit: int = 100,
    ) -> List[ScanTaskStatus]:
        """列出任务

        Args:
            status: 按状态筛选；传多个状态时命中任一即可
            limit: 返回数量限制

        Returns:
            任务列表
        """
        with self._lock:
            tasks = list(self._tasks.values())
            if status:
                wanted = {status} if isinstance(status, str) else set(status)
                tasks = [t for t in tasks if t.status in wanted]

            # 按可用时间倒序；未启动任务使用 created_at，坏时间戳稳定落到最后。
            tasks.sort(key=lambda t: (_normalized_task_time(t.started_at or t.created_at), t.task_id), reverse=True)
            return tasks[:limit]

    async def get_latest_completed_task(self) -> Optional[ScanTaskStatus]:
        """获取最近一次完成的任务

        Returns:
            最近完成的任务，无则返回 None
        """
        with self._lock:
            completed_tasks = [t for t in self._tasks.values() if t.status == "completed"]
            if not completed_tasks:
                return None
            # 按完成时间倒序
            completed_tasks.sort(
                key=lambda t: (_normalized_task_time(t.completed_at), t.task_id),
                reverse=True,
            )
            return completed_tasks[0]

    async def get_latest_active_task(self) -> Optional[ScanTaskStatus]:
        """获取最近一个仍在运行/等待/暂停的任务。

        主要用于前端刷新/重新进入页面时恢复扫描状态。
        """
        with self._lock:
            active = [t for t in self._tasks.values() if t.status in ("pending", "running", "paused")]
            if not active:
                return None

            def _task_time(task: ScanTaskStatus) -> datetime:
                started_at = _normalized_task_time(task.started_at)
                if started_at != datetime.min:
                    return started_at
                return _normalized_task_time(getattr(task, "created_at", None))

            active.sort(key=lambda task: (_task_time(task), task.task_id), reverse=True)
            return active[0]

    async def set_results(
        self,
        task_id: str,
        groups: List[DuplicateGroup],
    ) -> None:
        """设置任务的扫描结果

        Args:
            task_id: 任务 ID
            groups: 重复组列表
        """
        with self._lock:
            self._results[task_id] = _clone_groups(groups)

    async def get_results(
        self,
        task_id: str,
    ) -> Optional[List[DuplicateGroup]]:
        """获取任务的扫描结果

        Args:
            task_id: 任务 ID

        Returns:
            重复组列表，不存在返回 None
        """
        with self._lock:
            groups = self._results.get(task_id)
            return _clone_groups(groups) if groups is not None else None


# 全局单例
_task_store: Optional[TaskStore] = None


def get_task_store() -> TaskStore:
    """获取全局任务存储实例"""
    global _task_store
    if _task_store is None:
        _task_store = TaskStore()
        _wire_realtime_push(_task_store)
    return _task_store


def _wire_realtime_push(store: TaskStore) -> None:
    """为扫描任务存储注入 WebSocket 实时推送回调（状态变更 → 广播到 dedup.scan.<task_id>）。

    设计与 netdisk_rapid 一致：
    - 仅在 ``WEBSOCKET_ENABLED`` 开启时挂载；关闭则保持 None（零开销）。
    - 回调内部全程 try/except 兜底，绝不拖垮扫描主流程。
    - emit 前用 ``event_bus.is_active`` 短路，分发服务未启动时直接跳过。
    - snapshot 已是 jsonable dict（``ScanTaskStatus.to_dict()``），无敏感字段。
    """
    try:
        from settings.runtime import get_settings

        if not _settings_bool(getattr(get_settings(), "WEBSOCKET_ENABLED", True), default=True):
            return
    except Exception:
        return

    from core.websocket import emit, get_event_bus
    from core.websocket.channels import dedup_scan_channel

    bus = get_event_bus()

    def _on_task_change(task_id: str, snapshot: dict[str, Any]) -> None:
        if not bus.is_active:
            return
        try:
            emit(dedup_scan_channel(task_id), "scan.updated", {"task": snapshot})
        except Exception:
            from core.logging import get_biz_logger_adapter

            get_biz_logger_adapter(__name__).warn_once(
                "⚠️ 非关键异常已忽略：去重扫描实时推送失败（已抑制，不影响扫描执行）。建议：查看 traceback 确认事件总线状态；必要时设置 BIZ_DETAIL=1 输出细节。",
                key="dedup.realtime_push.failed",
                exc_info=True,
            )

    store.on_task_change = _on_task_change


def _normalized_task_time(value: Optional[str]) -> datetime:
    """Parse a task timestamp into naive UTC for stable ordering."""
    if not value:
        return datetime.min
    dt = parse_iso_datetime_utc(value)
    if dt is None:
        return datetime.min
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _apply_task_updates(
    task: ScanTaskStatus,
    *,
    status: Optional[str] = None,
    progress: Optional[float] = None,
    scanned_count: Optional[int] = None,
    total_count: Optional[int] = None,
    current_path: Optional[str] = None,
    duplicate_groups: Optional[int] = None,
    duplicate_files: Optional[int] = None,
    reclaimable_size: Optional[int] = None,
    error_message: Optional[str] = None,
    started_at: Optional[str] = None,
    completed_at: Optional[str] = None,
) -> None:
    """将非 None 的字段更新应用到任务对象（原地修改）。"""
    if status is not None:
        task.status = status
    if progress is not None:
        task.progress = progress
    if scanned_count is not None:
        task.scanned_count = scanned_count
    if total_count is not None:
        task.total_count = total_count
    if current_path is not None:
        task.current_path = current_path
    if duplicate_groups is not None:
        task.duplicate_groups = duplicate_groups
    if duplicate_files is not None:
        task.duplicate_files = duplicate_files
    if reclaimable_size is not None:
        task.reclaimable_size = reclaimable_size
    if error_message is not None:
        task.error_message = error_message
    if started_at is not None:
        task.started_at = started_at
    if completed_at is not None:
        task.completed_at = completed_at
