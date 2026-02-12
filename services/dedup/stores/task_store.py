"""扫描任务存储

实现任务状态的内存存储，支持任务创建、更新、查询、删除。
使用 asyncio.Lock 保证线程安全。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional

from ..models import ScanTaskStatus, DuplicateGroup


class TaskStore:
    """扫描任务存储"""
    
    def __init__(self) -> None:
        self._tasks: Dict[str, ScanTaskStatus] = {}
        self._results: Dict[str, List[DuplicateGroup]] = {}
        self._lock = asyncio.Lock()
    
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
        async with self._lock:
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
        async with self._lock:
            return self._tasks.get(task_id)
    
    async def update_task(
        self,
        task_id: str,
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
    ) -> Optional[ScanTaskStatus]:
        """更新任务状态
        
        Args:
            task_id: 任务 ID
            其他参数: 要更新的字段
            
        Returns:
            更新后的任务状态，不存在返回 None
        """
        async with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return None
            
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
            
            return task
    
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
        async with self._lock:
            if task_id in self._tasks:
                del self._tasks[task_id]
                self._results.pop(task_id, None)
                return True
            return False
    
    async def list_tasks(
        self,
        status: Optional[str] = None,
        limit: int = 100,
    ) -> List[ScanTaskStatus]:
        """列出任务
        
        Args:
            status: 按状态筛选
            limit: 返回数量限制
            
        Returns:
            任务列表
        """
        async with self._lock:
            tasks = list(self._tasks.values())
            if status:
                tasks = [t for t in tasks if t.status == status]
            # 按创建时间倒序（started_at 或 task_id）
            tasks.sort(
                key=lambda t: t.started_at or t.task_id,
                reverse=True,
            )
            return tasks[:limit]
    
    async def get_latest_completed_task(self) -> Optional[ScanTaskStatus]:
        """获取最近一次完成的任务
        
        Returns:
            最近完成的任务，无则返回 None
        """
        async with self._lock:
            completed_tasks = [
                t for t in self._tasks.values()
                if t.status == "completed"
            ]
            if not completed_tasks:
                return None
            # 按完成时间倒序
            completed_tasks.sort(
                key=lambda t: t.completed_at or "",
                reverse=True,
            )
            return completed_tasks[0]
    

    async def get_latest_active_task(self) -> Optional[ScanTaskStatus]:
        """获取最近一个仍在运行/等待/暂停的任务。

        主要用于前端刷新/重新进入页面时恢复扫描状态。
        """
        async with self._lock:
            active = [t for t in self._tasks.values() if t.status in ("pending", "running", "paused")]
            if not active:
                return None

            def _ts(s: Optional[str]) -> datetime:
                """Parse ISO timestamps into *UTC aware* datetimes for safe sorting.

                Never mix naive and aware datetimes in sort keys (would raise TypeError).
                Accept legacy values without tzinfo by assuming UTC.
                """
                if not s:
                    return datetime.min.replace(tzinfo=timezone.utc)
                dt = parse_iso_datetime_utc(s)
                if dt is None:
                    return datetime.min.replace(tzinfo=timezone.utc)
                return dt

            active.sort(key=lambda t: _ts(t.started_at) if t.started_at else _ts(getattr(t, 'created_at', None)), reverse=True)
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
        async with self._lock:
            self._results[task_id] = groups
    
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
        async with self._lock:
            return self._results.get(task_id)


# 全局单例
_task_store: Optional[TaskStore] = None


def get_task_store() -> TaskStore:
    """获取全局任务存储实例"""
    global _task_store
    if _task_store is None:
        _task_store = TaskStore()
    return _task_store
