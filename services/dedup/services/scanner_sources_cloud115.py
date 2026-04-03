from __future__ import annotations

from typing import Any, Callable, List, Optional

from . import scanner as core
from . import scanner_progress
from .scanner_source_enrich import enrich_media_file
from .scanner_source_filters import should_keep_115_file
from .scanner_source_progress import notify_source_progress


def _resolve_start_cid(options: Any) -> int:
    try:
        if getattr(options, "scope_cid", None) is not None:
            return int(options.scope_cid)
    except (ValueError, TypeError):
        return 0
    return 0


def _extract_fs_items(resp: dict[str, Any]) -> list[Any]:
    items = resp.get("data", [])
    if isinstance(items, dict):
        return items.get("data", [])
    return items if isinstance(items, list) else []


def _should_descend_into_directory(options: Any, file_info: Any) -> bool:
    if not options.recursive:
        return False
    if options.path_filter and (not file_info.path or options.path_filter not in file_info.path):
        return False
    return True


def _should_keep_115_file(options: Any, file_info: Any) -> bool:
    return should_keep_115_file(options, file_info)


async def _consume_115_items(
    scanner: Any,
    task_id: str,
    options: Any,
    items: list[Any],
    current_cid: int,
    directories_to_scan: list[int],
    files: List[Any],
    scanned_count: int,
    progress_callback: Optional[Callable[[Any], None]],
) -> int:
    from . import scanner_sources as source_helpers

    for item in items:
        file_info = source_helpers.parse_115_item(scanner, item, current_cid)
        if file_info.is_directory:
            if _should_descend_into_directory(options, file_info):
                try:
                    directories_to_scan.append(int(file_info.file_id))
                except (ValueError, TypeError):
                    continue
            continue

        if not _should_keep_115_file(options, file_info):
            continue

        enrich_media_file(file_info)
        files.append(file_info)
        scanned_count += 1
        if scanned_count % 100 == 0:
            await notify_source_progress(
                scanner,
                task_id,
                scanned_count,
                file_info.path or file_info.name,
                progress_callback,
            )
    return scanned_count


async def _scan_115_directory(
    scanner: Any,
    task_id: str,
    client: Any,
    current_cid: int,
    options: Any,
    directories_to_scan: list[int],
    files: List[Any],
    scanned_count: int,
    progress_callback: Optional[Callable[[Any], None]],
) -> int:
    offset = 0
    while True:
        resp = await client.fs_list_folders(cid=current_cid, offset=offset, limit=1000)
        items = _extract_fs_items(resp)
        if not items:
            return scanned_count
        scanned_count = await _consume_115_items(
            scanner,
            task_id,
            options,
            items,
            current_cid,
            directories_to_scan,
            files,
            scanned_count,
            progress_callback,
        )
        if len(items) < 1000:
            return scanned_count
        offset += 1000


async def scan_cloud115_source(
    scanner: Any,
    task_id: str,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> List[Any]:
    files: List[Any] = []
    try:
        from ..factory import get_cloud115_client

        client = get_cloud115_client()
        if client is None:
            core.logger.warn("⚠️ 115 扫描已跳过：未配置 CLOUD115_COOKIE，无法访问 115 网盘。建议在设置中配置 Cookie 后重试。")
            return files

        core.logger.run("▶️ 开始扫描 115 网盘：将遍历目录并收集媒体文件用于去重。失败将自动记录原因。", 任务ID=task_id)
        directories_to_scan = [_resolve_start_cid(options)]
        scanned_count = 0

        while directories_to_scan:
            if scanner._cancel_flags.get(task_id):
                core.logger.warn("⚠️ 扫描任务已取消：检测到取消标志，已停止后续扫描。建议如需继续请重新创建任务。", 任务ID=task_id)
                break
            await scanner_progress.check_pause(scanner, task_id)

            current_cid = directories_to_scan.pop(0)
            try:
                scanned_count = await _scan_115_directory(
                    scanner,
                    task_id,
                    client,
                    current_cid,
                    options,
                    directories_to_scan,
                    files,
                    scanned_count,
                    progress_callback,
                )
            except Exception as e:
                core.logger.warn(
                    "⚠️ 115 目录扫描失败：当前目录遍历失败，将跳过该目录继续后续扫描。建议检查 115 接口是否风控/限流并稍后重试。",
                    cid=current_cid,
                    错误=type(e).__name__,
                )

        core.logger.ok("✅ 115 扫描完成：已收集媒体文件列表。无需操作。", 任务ID=task_id, 文件数=len(files))
    except Exception as e:
        core.logger.fail(
            "❌ 115 扫描失败：扫描 115 网盘过程中发生异常。建议检查 Cookie/网络/风控状态并重试。",
            任务ID=task_id,
            错误=type(e).__name__,
            exc_info=True,
        )
    return files
