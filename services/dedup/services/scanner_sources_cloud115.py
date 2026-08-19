from __future__ import annotations

from importlib import import_module
from typing import Any, Callable, List, Optional

from . import scanner as core
from . import scanner_progress


def _scanner_sources_helpers_module():
    return import_module("services.dedup.services.scanner_sources")


def _bootstrap_module():
    return import_module("services.dedup.bootstrap")


async def scan_cloud115_source(
    scanner: Any,
    task_id: str,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> List[Any]:
    source_helpers = _scanner_sources_helpers_module()
    files: List[Any] = []
    try:
        client = _bootstrap_module().get_cloud115_client()
        if client is None:
            core.logger.warn("⚠️ 115 扫描已跳过：未配置 CLOUD115_COOKIE，无法访问 115 网盘。建议在设置中配置 Cookie 后重试。")
            return files

        core.logger.run("▶️ 开始扫描 115 网盘：将遍历目录并收集媒体文件用于去重。失败将自动记录原因。", 任务ID=task_id)
        directories_to_scan = [(source_helpers._resolve_start_cid(options), "")]
        scanned_count = 0

        while directories_to_scan:
            if scanner._cancel_flags.get(task_id):
                core.logger.warn("⚠️ 扫描任务已取消：检测到取消标志，已停止后续扫描。建议如需继续请重新创建任务。", 任务ID=task_id)
                break
            await scanner_progress.check_pause(scanner, task_id)

            current_cid, current_path = directories_to_scan.pop(0)
            try:
                scanned_count = await source_helpers._scan_115_directory(
                    scanner,
                    task_id,
                    client,
                    current_cid,
                    options,
                    directories_to_scan,
                    files,
                    scanned_count,
                    progress_callback,
                    current_path,
                )
            except Exception as e:
                core.logger.warn(
                    "⚠️ 115 目录扫描失败：当前目录遍历失败，已停止本次扫描以避免用不完整结果推进基线。建议检查 115 接口是否风控/限流并稍后重试。",
                    cid=current_cid,
                    错误=type(e).__name__,
                )
                raise

        core.logger.ok("✅ 115 扫描完成：已收集媒体文件列表。无需操作。", 任务ID=task_id, 文件数=len(files))
    except Exception as e:
        core.logger.fail(
            "❌ 115 扫描失败：扫描 115 网盘过程中发生异常。建议检查 Cookie/网络/风控状态并重试。",
            任务ID=task_id,
            错误=type(e).__name__,
            exc_info=True,
        )
        raise
    return files
