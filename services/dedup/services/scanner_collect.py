from __future__ import annotations

from importlib import import_module
from typing import Any, Callable, List, Optional, Tuple

from . import scanner as core


def _scanner_sources_module():
    return import_module("services.dedup.services.scanner_sources")


def _serialize_files(files: List[Any]) -> List[dict[str, Any]]:
    return [
        {
            "file_id": media_file.file_id,
            "path": media_file.path,
            "size": media_file.size,
            "sha1": media_file.sha1,
            "mtime": media_file.mtime,
        }
        for media_file in files
    ]


async def update_incremental_state(scanner: Any, task_id: str, target: str, files: List[Any]) -> None:
    await scanner._incremental_store.update_scan_state(
        target=target,
        task_id=task_id,
        files=_serialize_files(files),
    )


async def _scan_by_target(scanner: Any, task_id: str, options: Any, progress_callback: Optional[Callable[[Any], None]]) -> List[Any]:
    files: List[Any] = []
    target = options.target.lower() if options.target else "all"
    scanner_sources = _scanner_sources_module()
    if target in ("115", "all"):
        files.extend(await scanner_sources.scan_cloud115(scanner, task_id, options, progress_callback))
    if target in ("emby", "all"):
        files.extend(await scanner_sources.scan_emby(scanner, task_id, options, progress_callback))
    return files


def _apply_incremental_flags(files: List[Any], incremental_result: Any) -> List[Any]:
    changed_ids = set(incremental_result.new_files + incremental_result.modified_files)
    for media_file in files:
        if media_file.file_id in incremental_result.new_files:
            media_file.file_status = "new"
        elif media_file.file_id in incremental_result.modified_files:
            media_file.file_status = "modified"
        else:
            media_file.file_status = "existing"
    return [media_file for media_file in files if media_file.file_id in changed_ids]


async def _apply_incremental_scan(scanner: Any, options: Any, files: List[Any]) -> tuple[List[Any], Any | None]:
    if not options.incremental or not files:
        return files, None

    incremental_result = await scanner._incremental_store.compare_files(
        target=options.target,
        current_files=_serialize_files(files),
    )
    # ``filtered_files`` is for duplicate grouping only. The incremental store
    # must still be refreshed with the full source snapshot; otherwise a scan
    # where every file is ``existing`` would overwrite state with an empty list
    # and make those files look ``new`` again next time.
    incremental_result.state_files = list(files)
    filtered_files = _apply_incremental_flags(files, incremental_result)
    core.logger.detail(
        "增量扫描 - 需处理文件数=%d (新增=%d, 修改=%d)",
        len(filtered_files),
        incremental_result.total_new,
        incremental_result.total_modified,
    )
    return filtered_files, incremental_result


async def _notify_collect_progress(scanner: Any, task_id: str, files: List[Any], progress_callback: Optional[Callable[[Any], None]]) -> None:
    await scanner._task_store.update_task(
        task_id,
        progress=50.0,
        scanned_count=len(files),
        total_count=len(files),
        current_path="扫描完成",
    )
    if progress_callback:
        task = await scanner._task_store.get_task(task_id)
        if task:
            try:
                progress_callback(task)
            except Exception:
                core.logger.warn(
                    "⚠️ 扫描进度通知已降级：collect 阶段进度回调抛出异常，已忽略回调失败并继续扫描。建议检查上层订阅者实现。",
                    任务ID=task_id,
                    exc_info=True,
                )


async def collect_files(
    scanner: Any,
    task_id: str,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> Tuple[List[Any], Any | None]:
    files = await _scan_by_target(scanner, task_id, options, progress_callback)
    filtered_files, incremental_result = await _apply_incremental_scan(scanner, options, files)
    if options.incremental and incremental_result:
        core.logger.detail(
            "增量扫描统计 - 新增=%d 修改=%d 已存在=%d 已删除=%d",
            incremental_result.total_new,
            incremental_result.total_modified,
            incremental_result.total_existing,
            incremental_result.total_deleted,
        )
    await _notify_collect_progress(scanner, task_id, filtered_files, progress_callback)
    return filtered_files, incremental_result
