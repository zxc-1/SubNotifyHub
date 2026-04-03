from __future__ import annotations

import os
from typing import Any, Callable, List, Optional, Tuple

from . import scanner as core
from . import scanner_progress
from .scanner_source_enrich import enrich_media_file
from .scanner_source_progress import notify_source_progress


async def _load_emby_context(options: Any) -> Tuple[Any, str, str, list[str], str | None]:
    from core.http import get_http_client
    from settings.runtime import get_settings

    settings = get_settings()
    base = str(getattr(settings, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
    api_key = str(getattr(settings, "EMBY_API_KEY", "") or "").strip()
    if not base or not api_key:
        return None, base, api_key, [], None

    http = await get_http_client()
    lib_name = str(getattr(options, "emby_library", "") or "").strip()
    if not lib_name:
        return http, base, api_key, [], None

    try:
        resp = await http.get(f"{base}/Library/VirtualFolders", params={"api_key": api_key}, timeout=30.0)
        if int(resp.status_code) >= 400:
            return http, base, api_key, [], None
        for library in resp.json() or []:
            if not isinstance(library, dict):
                continue
            if str(library.get("Name") or "").strip().lower() != lib_name.lower():
                continue
            locations = library.get("Locations") or []
            normalized_locations = [str(loc).strip() for loc in locations if str(loc).strip()]
            parent_id = str(library.get("ItemId") or library.get("Id") or "").strip() or None
            return http, base, api_key, normalized_locations, parent_id
    except Exception:
        return http, base, api_key, [], None
    return http, base, api_key, [], None


def _build_emby_params(api_key: str, start: int, limit: int, parent_id: str | None) -> dict[str, Any]:
    params = {
        "api_key": api_key,
        "Recursive": "true",
        "IncludeItemTypes": "Movie,Episode,Video",
        "Fields": "MediaSources,Path,ProviderIds,SeriesName,IndexNumber,ParentIndexNumber,SeriesId",
        "StartIndex": start,
        "Limit": limit,
    }
    if parent_id:
        params["ParentId"] = parent_id
    return params


def _path_matches_library(path: str, locations: list[str], parent_id: str | None) -> bool:
    if not locations or parent_id:
        return True
    normalized_path = path.replace("\\", "/").lower()
    for location in locations:
        normalized_location = str(location).replace("\\", "/").lower()
        if normalized_path.startswith(normalized_location):
            return True
    return False


def _iter_media_sources(item: dict[str, Any]) -> list[dict[str, Any]]:
    media_sources = item.get("MediaSources") or []
    if media_sources:
        return [source for source in media_sources if isinstance(source, dict)]
    return [{"Path": item.get("Path"), "Size": 0}]


def _build_emby_media_file(item_id: str, path: str, size: int) -> Any:
    name = os.path.basename(path)
    media_file = core.MediaFile(
        file_id=f"emby:{item_id}",
        path=path,
        name=name or path,
        size=size,
        sha1=None,
        data_source="emby",
        is_directory=False,
    )
    enrich_media_file(media_file)
    return media_file


async def _consume_emby_items(
    scanner: Any,
    task_id: str,
    options: Any,
    items: list[Any],
    locations: list[str],
    parent_id: str | None,
    files: List[Any],
    scanned_count: int,
    progress_callback: Optional[Callable[[Any], None]],
) -> int:
    for item in items:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("Id") or item.get("id") or "").strip()
        if not item_id:
            continue

        for media_source in _iter_media_sources(item):
            path = str(media_source.get("Path") or item.get("Path") or "").strip()
            if not path or not _path_matches_library(path, locations, parent_id):
                continue
            if options.path_filter and options.path_filter not in path:
                continue

            name = os.path.basename(path)
            if options.video_only and not core.is_video_file(name):
                continue

            try:
                size = int(media_source.get("Size") or 0)
            except Exception:
                size = 0

            files.append(_build_emby_media_file(item_id, path, size))
            scanned_count += 1
            if scanned_count % 200 == 0:
                await notify_source_progress(scanner, task_id, scanned_count, path, progress_callback)
    return scanned_count


async def scan_emby_source(
    scanner: Any,
    task_id: str,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> List[Any]:
    files: List[Any] = []
    try:
        http, base, api_key, locations, parent_id = await _load_emby_context(options)
        if http is None or not base or not api_key:
            core.logger.warn("⚠️ Emby 扫描已跳过：未配置 EMBY_BASE_URL/EMBY_API_KEY。建议在设置中配置后重试。")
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

            params = _build_emby_params(api_key, start, limit, parent_id)
            resp = await http.get(f"{base}/Items", params=params, timeout=60.0)
            if int(resp.status_code) >= 400:
                core.logger.warn(
                    "⚠️ 获取 Emby Items 失败：Emby 返回非 2xx 状态码，将跳过本次请求并继续。建议检查 Emby 服务状态与 API Key 权限。",
                    状态码=int(resp.status_code),
                )
                break

            payload = resp.json() or {}
            items = payload.get("Items") or []
            if not items:
                break

            scanned = await _consume_emby_items(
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
    return files
