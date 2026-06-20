from __future__ import annotations

from importlib import import_module
from typing import Any, Callable, List, Optional

from . import scanner as core
from . import scanner_progress


def _scanner_sources_helpers_module():
    return import_module("services.dedup.services.scanner_sources")


async def scan_emby_source(
    scanner: Any,
    task_id: str,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> List[Any]:
    source_helpers = _scanner_sources_helpers_module()
    files: List[Any] = []
    try:
        http, base, api_key, locations, parent_id = await source_helpers._load_emby_context(options)
        if http is None or not base or not api_key:
            core.logger.warn("⚠️ Emby 扫描已跳过：未配置 EMBY_BASE_URL/EMBY_API_KEY。建议在设置中配置后重试。")
            return files
        requested_library = str(getattr(options, "emby_library", "") or "").strip()
        if requested_library and not parent_id and not locations:
            core.logger.warn(
                "⚠️ Emby 扫描已跳过：指定的媒体库无法解析，已停止以避免误扫全库。建议检查 Emby 媒体库名称或 /Library/VirtualFolders 响应格式。",
                任务ID=task_id,
                媒体库=requested_library,
            )
            return files

        core.logger.run("▶️ 开始扫描 Emby：将从 Emby 获取媒体库条目用于去重。失败将自动记录原因。", 任务ID=task_id)
        start = 0
        limit = 200
        scanned = 0

        while True:
            if scanner._cancel_flags.get(task_id):
                core.logger.warn("⚠️ 扫描任务已取消：检测到取消标志，已停止后续扫描。建议如需继续请重新创建任务。", 任务ID=task_id)
                break
            await scanner_progress.check_pause(scanner, task_id)

            params = source_helpers._build_emby_params(api_key, start, limit, parent_id)
            resp = await http.get(f"{base}/Items", params=params, timeout=60.0)
            if int(resp.status_code) >= 400:
                core.logger.warn(
                    "⚠️ 获取 Emby Items 失败：Emby 返回非 2xx 状态码，已停止本次扫描以避免用不完整结果推进基线。建议检查 Emby 服务状态与 API Key 权限。",
                    状态码=int(resp.status_code),
                )
                raise RuntimeError(f"Emby Items request failed: status={int(resp.status_code)}")

            payload = resp.json() or {}
            if not isinstance(payload, dict):
                core.logger.warn(
                    "⚠️ Emby 扫描已停止：Emby Items 返回 JSON 不是对象，无法安全读取媒体条目。建议检查 Emby /Items 响应格式。",
                    任务ID=task_id,
                )
                break
            items = payload.get("Items") or []
            if not isinstance(items, list):
                core.logger.warn(
                    "⚠️ Emby 扫描已停止：Emby Items 字段不是列表，无法安全读取媒体条目。建议检查 Emby /Items 响应格式。",
                    任务ID=task_id,
                )
                break
            if not items:
                break

            scanned = await source_helpers._consume_emby_items(
                scanner,
                task_id,
                options,
                items,
                locations,
                parent_id,
                files,
                scanned,
                progress_callback,
            )
            start += len(items)
            total_count = int(payload.get("TotalRecordCount") or 0)
            if total_count and start >= total_count:
                break
            if len(items) < limit:
                break

        core.logger.ok("✅ Emby 扫描完成：已收集媒体文件列表。无需操作。", 任务ID=task_id, 文件数=len(files))
    except Exception as e:
        core.logger.fail(
            "❌ Emby 扫描失败：扫描 Emby 过程中发生异常。建议检查 Emby 连接/网络/限流并重试。",
            任务ID=task_id,
            错误=type(e).__name__,
            exc_info=True,
        )
        raise
    return files
