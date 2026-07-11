from __future__ import annotations

import asyncio
import time
from importlib import import_module
from typing import Any, Callable, Optional

from . import scanner as core


def _scanner_finalize_module():
    return import_module("services.dedup.services.scanner_finalize")


def _find_active_task_id(scanner: Any) -> Optional[str]:
    """返回一个仍在运行（未 done）的扫描任务 id；无则 None。

    双击“扫描”会近乎同时发两个 POST，各自新建任务并发扫同一库；这里用内存态
    _running_tasks 作为活跃信号（扫描结束时 _cleanup_runtime_state 会将其 pop），
    命中则复用而非新建。"""
    running_tasks = getattr(scanner, "_running_tasks", None)
    if not running_tasks:
        return None
    for existing_id, async_task in running_tasks.items():
        done = getattr(async_task, "done", None)
        if callable(done) and not done():
            return existing_id
    return None


async def start_scan(
    scanner: Any,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> str:
    # 检查活跃任务 → 创建 必须在锁内原子完成，否则双击的两个请求会各查到“无活跃任务”
    # 再各自创建（TOCTOU 竞态）。锁用 getattr 兜底：契约测试构造的替身 scanner 无此属性时
    # 退化为单次调用无需串行化，不改变行为。
    lock = getattr(scanner, "_start_lock", None) or asyncio.Lock()
    async with lock:
        active_id = _find_active_task_id(scanner)
        if active_id is not None:
            core.logger.fetch(
                "ℹ️ 已有扫描任务在运行：本次启动请求复用现有任务，未新建。建议等待当前扫描完成。",
                任务ID=active_id,
            )
            return active_id
        return await _start_scan_locked(scanner, options, progress_callback)


async def _start_scan_locked(
    scanner: Any,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> str:
    task = await scanner._task_store.create_task(scan_target=options.scan_target, scan_paths=options.scan_paths)
    task_id = task.task_id

    scanner._cancel_flags[task_id] = False
    scanner._pause_flags[task_id] = False
    scanner._pause_events[task_id] = asyncio.Event()
    scanner._pause_events[task_id].set()
    scanner._scan_stats[task_id] = {
        "start_time": time.perf_counter(),
        "processed_count": 0,
        "total_count": 0,
        "estimated_remaining_seconds": None,
    }

    try:
        async_task = core.create_task_logged(
            _scanner_finalize_module().run_scan(scanner, task_id, options, progress_callback),
            name=f"dedup_scan:{task_id}",
            log=core.logger,
        )
    except Exception:
        scanner._cancel_flags.pop(task_id, None)
        scanner._pause_flags.pop(task_id, None)
        scanner._pause_events.pop(task_id, None)
        scanner._scan_stats.pop(task_id, None)
        scanner._running_tasks.pop(task_id, None)
        delete_task = getattr(scanner._task_store, "delete_task", None)
        if callable(delete_task):
            await delete_task(task_id)
        raise
    scanner._running_tasks[task_id] = async_task
    return task_id


async def get_task_status(scanner: Any, task_id: str) -> Any:
    return await scanner._task_store.get_task(task_id)


async def cancel_task(scanner: Any, task_id: str) -> bool:
    task = await scanner._task_store.get_task(task_id)
    if task is None:
        core.logger.fetch("ℹ️ 暂停扫描任务已跳过：未找到对应任务。建议检查任务ID是否正确。", 任务ID=task_id)
        return False
    if task.status not in ("pending", "running", "paused"):
        return False

    cancelled_task = await scanner._task_store.cancel_task(task_id)
    if cancelled_task is None:
        return False

    scanner._cancel_flags[task_id] = True
    if task_id in scanner._pause_events:
        scanner._pause_events[task_id].set()
    async_task = scanner._running_tasks.get(task_id)
    if async_task and not async_task.done():
        async_task.cancel()

    scanner._running_tasks.pop(task_id, None)
    scanner._cancel_flags.pop(task_id, None)
    scanner._pause_flags.pop(task_id, None)
    scanner._pause_events.pop(task_id, None)
    scanner._scan_stats.pop(task_id, None)

    return True


async def pause_task(scanner: Any, task_id: str) -> bool:
    task = await scanner._task_store.get_task(task_id)
    if task is None:
        core.logger.fetch("ℹ️ 暂停扫描任务已跳过：未找到对应任务。建议检查任务ID是否正确。", 任务ID=task_id)
        return False
    running_tasks = getattr(scanner, "_running_tasks", None)
    pause_events = getattr(scanner, "_pause_events", None)
    if running_tasks is None or pause_events is None or task_id not in running_tasks or task_id not in pause_events:
        core.logger.fetch(
            "ℹ️ 暂停扫描任务已跳过：任务缺少运行时句柄，可能已在进程重启后失去上下文。建议重新发起扫描任务。",
            任务ID=task_id,
        )
        return False
    if task.status != "running":
        core.logger.fetch("ℹ️ 暂停扫描任务已跳过：任务当前状态不支持暂停。建议先确认任务是否正在运行。", 任务ID=task_id, 当前状态=str(task.status))
        return False

    updated_task = await scanner._task_store.update_task(task_id, status="paused")
    if updated_task is None:
        return False

    scanner._pause_flags[task_id] = True
    if task_id in scanner._pause_events:
        scanner._pause_events[task_id].clear()

    core.logger.ok("✅ 扫描任务已暂停：任务已进入暂停状态。无需操作。", 任务ID=task_id)
    return True


async def resume_task(scanner: Any, task_id: str) -> bool:
    task = await scanner._task_store.get_task(task_id)
    if task is None:
        core.logger.fetch("ℹ️ 恢复扫描任务已跳过：未找到对应任务。建议检查任务ID是否正确。", 任务ID=task_id)
        return False
    running_tasks = getattr(scanner, "_running_tasks", None)
    pause_events = getattr(scanner, "_pause_events", None)
    if running_tasks is None or pause_events is None or task_id not in running_tasks or task_id not in pause_events:
        core.logger.fetch(
            "ℹ️ 恢复扫描任务已跳过：任务缺少运行时句柄，可能已在进程重启后失去上下文。建议重新发起扫描任务。",
            任务ID=task_id,
        )
        return False
    if task.status != "paused":
        core.logger.fetch("ℹ️ 恢复扫描任务已跳过：任务当前状态不支持恢复。建议先确认任务是否处于暂停状态。", 任务ID=task_id, 当前状态=str(task.status))
        return False

    updated_task = await scanner._task_store.update_task(task_id, status="running")
    if updated_task is None:
        return False

    scanner._pause_flags[task_id] = False
    if task_id in scanner._pause_events:
        scanner._pause_events[task_id].set()

    core.logger.ok("✅ 扫描任务已恢复：任务已继续运行。无需操作。", 任务ID=task_id)
    return True


async def get_last_scan_time(scanner: Any, target: str) -> Optional[str]:
    return await scanner._incremental_store.get_last_scan_time(target)
