from __future__ import annotations

import asyncio
from importlib import import_module
from typing import Any, Callable, Optional

from core.time_utils import utc_now_iso_z

from ..models import ScanOptions
from ..stores.scan_store import ScanResult, ScanSummary
from . import scanner as core


def _scanner_collect_module():
    return import_module("services.dedup.services.scanner_collect")


def _scanner_grouping_module():
    return import_module("services.dedup.services.scanner_grouping")


async def get_results(scanner: Any, task_id: str) -> Any:
    groups = await scanner._task_store.get_results(task_id)
    if groups is not None:
        return groups
    history_result = await _load_history_result(task_id)
    return history_result.groups if history_result is not None else None


async def get_duplicate_groups(scanner: Any, task_id: str | None = None) -> Any:
    groups, _effective_task_id = await get_duplicate_groups_with_task_id(scanner, task_id)
    return groups


async def _load_history_result(task_id: str) -> Any:
    from services.dedup import get_scan_store

    return await get_scan_store().load(task_id)


async def _load_latest_history_result() -> Any:
    from services.dedup import get_scan_store

    store = get_scan_store()
    entries, _total = await store.list_history(page=1, page_size=1, status="completed")
    if not entries:
        return None
    return await store.load(entries[0].task_id)


async def _groups_from_history_result(result: Any) -> tuple[Any, str | None]:
    if result is None:
        return None, None
    return result.groups, result.task_id


async def get_duplicate_groups_with_task_id(scanner: Any, task_id: str | None = None) -> tuple[Any, str | None]:
    if task_id:
        groups = await scanner._task_store.get_results(task_id)
        if groups is not None:
            return groups, task_id
        return await _groups_from_history_result(await _load_history_result(task_id))

    latest_task = await scanner._task_store.get_latest_completed_task()
    if latest_task:
        groups = await scanner._task_store.get_results(latest_task.task_id)
        if groups is not None:
            return groups, latest_task.task_id
        return await _groups_from_history_result(await _load_history_result(latest_task.task_id))
    return await _groups_from_history_result(await _load_latest_history_result())


def _summarize_groups(groups: list[Any]) -> tuple[int, int, int]:
    total_groups = len(groups)
    total_files = sum(group.file_count for group in groups)
    total_reclaimable = sum(group.reclaimable_size for group in groups)
    return total_groups, total_files, total_reclaimable


def _normalize_scan_options(options: Any) -> ScanOptions:
    if isinstance(options, ScanOptions):
        return options
    target = getattr(options, "target", "all")
    if target not in ("115", "emby", "all"):
        target = "all"
    return ScanOptions(
        target=target,
        video_only=bool(getattr(options, "video_only", True)),
        recursive=bool(getattr(options, "recursive", True)),
        path_filter=getattr(options, "path_filter", None),
        scope_cid=getattr(options, "scope_cid", None),
        emby_library=getattr(options, "emby_library", None),
        incremental=bool(getattr(options, "incremental", False)),
    )


async def _persist_scan_history(
    scanner: Any,
    task_id: str,
    options: Any,
    groups: list[Any],
    *,
    total_groups: int,
    total_files: int,
    total_reclaimable: int,
    total_scanned: int,
) -> None:
    if not all(hasattr(group, "to_dict") for group in groups):
        return

    from services.dedup import get_index_service, get_scan_store

    task = await scanner._task_store.get_task(task_id)
    scan_time = getattr(task, "completed_at", None) or utc_now_iso_z(timespec="seconds")
    result = ScanResult(
        task_id=task_id,
        scan_time=scan_time,
        options=_normalize_scan_options(options),
        summary=ScanSummary(
            duplicate_groups=total_groups,
            duplicate_files=total_files,
            reclaimable_size=total_reclaimable,
            total_scanned=total_scanned,
        ),
        groups=groups,
        status="completed",
    )
    await get_scan_store().save(result)
    await get_index_service().replace_task_snapshot(task_id, groups)


def _cleanup_runtime_state(scanner: Any, task_id: str) -> None:
    scanner._running_tasks.pop(task_id, None)
    scanner._cancel_flags.pop(task_id, None)
    scanner._pause_flags.pop(task_id, None)
    scanner._pause_events.pop(task_id, None)
    scanner._scan_stats.pop(task_id, None)


async def _notify_completion(
    scanner: Any,
    task_id: str,
    progress_callback: Optional[Callable[[Any], None]],
) -> None:
    if not progress_callback:
        return
    task = await scanner._task_store.get_task(task_id)
    if task:
        try:
            progress_callback(task)
        except Exception:
            core.logger.warn(
                "⚠️ 扫描完成通知已降级：进度回调抛出异常，但任务已完成，已忽略回调失败。建议检查上层订阅者实现。",
                任务ID=task_id,
                exc_info=True,
            )


async def run_scan(
    scanner: Any,
    task_id: str,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> None:
    try:
        scanner_collect = _scanner_collect_module()
        scanner_grouping = _scanner_grouping_module()
        await scanner._task_store.start_task(task_id)

        files, incremental_result = await scanner_collect.collect_files(
            scanner,
            task_id,
            options,
            progress_callback,
        )
        if scanner._cancel_flags.get(task_id):
            return

        if options.incremental and incremental_result:
            core.logger.detail(
                "增量扫描统计 - 新增=%d 修改=%d 已存在=%d 已删除=%d",
                incremental_result.total_new,
                incremental_result.total_modified,
                incremental_result.total_existing,
                incremental_result.total_deleted,
            )

        groups = await scanner_grouping.group_duplicates(
            scanner,
            task_id,
            files,
            options,
            progress_callback,
        )
        if scanner._cancel_flags.get(task_id):
            return

        total_groups, total_files, total_reclaimable = _summarize_groups(groups)
        await scanner._task_store.set_results(task_id, groups)
        state_files = getattr(incremental_result, "state_files", files) if incremental_result is not None else files
        await scanner_collect.update_incremental_state(scanner, task_id, options.target, state_files)
        await scanner._task_store.complete_task(
            task_id,
            duplicate_groups=total_groups,
            duplicate_files=total_files,
            reclaimable_size=total_reclaimable,
        )
        await _persist_scan_history(
            scanner,
            task_id,
            options,
            groups,
            total_groups=total_groups,
            total_files=total_files,
            total_reclaimable=total_reclaimable,
            total_scanned=len(files),
        )
        await _notify_completion(scanner, task_id, progress_callback)
    except asyncio.CancelledError:
        core.logger.warn("⚠️ 扫描任务已取消：检测到取消标志，已停止后续扫描。建议如需继续请重新创建任务。", 任务ID=task_id)
        task = await scanner._task_store.get_task(task_id)
        if task is None or getattr(task, "status", None) != "cancelled":
            await scanner._task_store.cancel_task(task_id)
    except Exception as exc:
        core.logger.fail(
            "❌ 扫描任务失败：扫描过程中发生未处理异常。建议查看错误堆栈并检查数据源连通性。",
            任务ID=task_id,
            错误=type(exc).__name__,
            exc_info=True,
        )
        await scanner._task_store.fail_task(task_id, str(exc))
    finally:
        _cleanup_runtime_state(scanner, task_id)
