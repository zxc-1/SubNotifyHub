from __future__ import annotations

import os
from typing import Any, Callable, List, Optional, Tuple

from . import scanner as core
from . import scanner_progress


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


def _enrich_media_file(file_info: Any) -> None:
    file_info.resolution = core.detect_resolution(file_info.path)
    file_info.codec = core.detect_codec(file_info.path)
    file_info.source = core.detect_source(file_info.path)
    file_info.has_chinese_sub = core.detect_chinese_sub(file_info.path)
    file_info.is_uncensored = core.detect_uncensored(file_info.path)
    file_info.media_id = core.extract_media_id_from_path(file_info.path)


async def _notify_source_progress(
    scanner: Any,
    task_id: str,
    scanned_count: int,
    current_path: str,
    progress_callback: Optional[Callable[[Any], None]],
) -> None:
    await scanner._task_store.update_task(
        task_id,
        progress=min(45.0, scanned_count / 100),
        scanned_count=scanned_count,
        current_path=current_path[:50],
    )
    if progress_callback:
        task = await scanner._task_store.get_task(task_id)
        if task:
            progress_callback(task)


def _should_keep_115_file(options: Any, file_info: Any) -> bool:
    if options.video_only and not core.is_video_file(file_info.name):
        return False
    if options.path_filter and options.path_filter not in file_info.path:
        return False
    return True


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
    for item in items:
        file_info = parse_115_item(scanner, item, current_cid)
        if file_info.is_directory:
            if _should_descend_into_directory(options, file_info):
                try:
                    directories_to_scan.append(int(file_info.file_id))
                except (ValueError, TypeError):
                    continue
            continue

        if not _should_keep_115_file(options, file_info):
            continue

        _enrich_media_file(file_info)
        files.append(file_info)
        scanned_count += 1
        if scanned_count % 100 == 0:
            await _notify_source_progress(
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


async def scan_cloud115(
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
    _enrich_media_file(media_file)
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
                await _notify_source_progress(scanner, task_id, scanned_count, path, progress_callback)
    return scanned_count


async def scan_emby(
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


def parse_115_item(scanner: Any, item: dict, parent_cid: int = 0) -> Any:
    del scanner, parent_cid
    file_id = str(item.get("fid") or item.get("file_id") or item.get("id") or item.get("cid") or "")
    name = str(item.get("n") or item.get("file_name") or item.get("name") or "")

    size = 0
    try:
        size = int(item.get("s") or item.get("size") or item.get("file_size") or 0)
    except (ValueError, TypeError):
        size = 0

    sha1 = str(item.get("sha") or item.get("sha1") or "")
    pick_code = str(item.get("pick_code") or item.get("pc") or "")
    is_directory = bool((item.get("cid") and not item.get("fid")) or item.get("is_dir") or item.get("type") == "folder")
    path = str(item.get("path") or item.get("p") or "")
    if not path and name:
        path = f"/{name}"

    mtime = None
    try:
        raw_mtime = item.get("te") or item.get("time_edit") or item.get("utime")
        if raw_mtime:
            mtime = str(raw_mtime)
    except (ValueError, TypeError):
        mtime = None

    return core.MediaFile(
        file_id=file_id,
        name=name,
        path=path,
        size=size,
        sha1=sha1,
        pick_code=pick_code,
        is_directory=is_directory,
        mtime=mtime,
    )
