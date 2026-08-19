from __future__ import annotations

import os
from importlib import import_module
from typing import Any, Callable, List, Optional, Tuple

from . import scanner as core


def _scanner_sources_cloud115_module():
    return import_module("services.dedup.services.scanner_sources_cloud115")


def _scanner_sources_emby_module():
    return import_module("services.dedup.services.scanner_sources_emby")


def _resolve_start_cid(options: Any) -> int:
    try:
        if getattr(options, "scope_cid", None) is not None:
            scope_cid = int(options.scope_cid)
            return scope_cid if scope_cid >= 0 else 0
    except (ValueError, TypeError):
        return 0
    return 0


def _extract_fs_items(resp: dict[str, Any]) -> list[Any]:
    items = resp.get("data")
    if items is None:
        return []
    if isinstance(items, dict):
        nested_items = items.get("data", [])
        if isinstance(nested_items, list):
            return nested_items
        raise ValueError("Cloud115 fs_list_folders data.data must be a list")
    if isinstance(items, list):
        return items
    raise ValueError("Cloud115 fs_list_folders data must be a list")


def _parse_cloud115_is_dir(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _should_descend_into_directory(options: Any, file_info: Any) -> bool:
    if not options.recursive:
        return False
    path_filter = str(options.path_filter or "").replace("\\", "/").rstrip("/")
    directory_path = str(file_info.path or "").replace("\\", "/").rstrip("/")
    if path_filter and path_filter not in directory_path:
        if not directory_path:
            return False
        if path_filter.startswith("/"):
            return path_filter.startswith(f"{directory_path}/")
    return True


def _enrich_media_file(file_info: Any) -> None:
    file_info.resolution = core.detect_resolution(file_info.path)
    file_info.codec = core.detect_codec(file_info.path)
    file_info.source = core.detect_source(file_info.path)
    file_info.has_chinese_sub = core.detect_chinese_sub(file_info.path)
    file_info.is_uncensored = core.detect_uncensored(file_info.path)
    file_info.media_id = core.extract_media_id_from_path(file_info.path)


_COLLECT_PHASE_CEILING = 45.0
# 无上游总数时渐近逼近上限的半程点：scanned 达到该值时进度约为上限的一半。
_COLLECT_PHASE_HALFLIFE = 20000


def _collect_phase_progress(scanned_count: int, total_count: int) -> float:
    """采集阶段（占总进度 0-45%）的百分比。

    - total_count 已知（Emby TotalRecordCount）：按真实比例推进，封顶 45。
      scanned 可能因跨 MediaSource 展开而超过 item 总数，故仍需封顶。
    - total_count 未知（115 无上游总数）：随 scanned 单调递增、渐近逼近 45 但
      永不触顶，避免旧公式 ``min(45, scanned/100)`` 扫过 4500 文件后永久钉死。
    """
    scanned = max(0, scanned_count)
    if total_count and total_count > 0:
        return min(_COLLECT_PHASE_CEILING, _COLLECT_PHASE_CEILING * scanned / total_count)
    return _COLLECT_PHASE_CEILING * scanned / (scanned + _COLLECT_PHASE_HALFLIFE)


async def _notify_source_progress(
    scanner: Any,
    task_id: str,
    scanned_count: int,
    current_path: str,
    progress_callback: Optional[Callable[[Any], None]],
    total_count: int = 0,
) -> None:
    await scanner._task_store.update_task(
        task_id,
        progress=_collect_phase_progress(scanned_count, total_count),
        scanned_count=scanned_count,
        total_count=total_count or None,
        current_path=current_path[:50],
    )
    if progress_callback:
        task = await scanner._task_store.get_task(task_id)
        if task:
            try:
                progress_callback(task)
            except Exception:
                core.logger.warn(
                    "⚠️ 扫描进度通知已降级：source 阶段进度回调抛出异常，已忽略回调失败并继续扫描。建议检查上层订阅者实现。",
                    任务ID=task_id,
                    exc_info=True,
                )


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
    directories_to_scan: list[tuple[int, str]],
    files: List[Any],
    scanned_count: int,
    progress_callback: Optional[Callable[[Any], None]],
    current_path: str = "",
) -> int:
    for item in items:
        if not isinstance(item, dict):
            continue
        file_info = parse_115_item(scanner, item, current_cid, current_path)
        if file_info.is_directory:
            if _should_descend_into_directory(options, file_info):
                try:
                    directories_to_scan.append((int(file_info.file_id), file_info.path))
                except (ValueError, TypeError):
                    continue
            continue

        if not str(file_info.file_id or "").strip():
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
    directories_to_scan: list[tuple[int, str]],
    files: List[Any],
    scanned_count: int,
    progress_callback: Optional[Callable[[Any], None]],
    current_path: str = "",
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
            current_path,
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
    return await _scanner_sources_cloud115_module().scan_cloud115_source(
        scanner,
        task_id,
        options,
        progress_callback,
    )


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
            parent_id = _normalize_emby_parent_id(library.get("ItemId") or library.get("Id"))
            locations = library.get("Locations") or []
            if not isinstance(locations, list):
                return http, base, api_key, [], parent_id
            normalized_locations = [loc.strip() for loc in locations if isinstance(loc, str) and loc.strip()]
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


def _normalize_emby_parent_id(value: Any) -> str | None:
    if value is None or isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    return str(value).strip() or None


def _path_matches_library(path: str, locations: list[str], parent_id: str | None) -> bool:
    if not locations or parent_id:
        return True
    normalized_path = path.replace("\\", "/").lower()
    for location in locations:
        normalized_location = str(location).replace("\\", "/").lower().rstrip("/")
        if not normalized_location:
            continue
        if normalized_location == "/" or normalized_path == normalized_location or normalized_path.startswith(f"{normalized_location}/"):
            return True
    return False


def _iter_media_sources(item: dict[str, Any]) -> list[dict[str, Any]]:
    media_sources = item.get("MediaSources") or []
    if isinstance(media_sources, list) and media_sources:
        valid_sources = [source for source in media_sources if isinstance(source, dict)]
        if valid_sources:
            return valid_sources
    if isinstance(media_sources, dict):
        return [media_sources]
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
    total_count: int = 0,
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
                await _notify_source_progress(scanner, task_id, scanned_count, path, progress_callback, total_count)
    return scanned_count


async def scan_emby(
    scanner: Any,
    task_id: str,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> List[Any]:
    return await _scanner_sources_emby_module().scan_emby_source(
        scanner,
        task_id,
        options,
        progress_callback,
    )


def parse_115_item(scanner: Any, item: dict, parent_cid: int = 0, parent_path: str = "") -> Any:
    del scanner
    file_id = str(item.get("fid") or item.get("file_id") or item.get("id") or item.get("cid") or "")
    name = str(item.get("n") or item.get("file_name") or item.get("name") or "")

    size = 0
    try:
        size = int(item.get("s") or item.get("size") or item.get("file_size") or 0)
    except (ValueError, TypeError):
        size = 0

    sha1 = str(item.get("sha") or item.get("sha1") or "")
    pick_code = str(item.get("pick_code") or item.get("pc") or "")
    is_directory = bool(
        (item.get("cid") and not item.get("fid")) or _parse_cloud115_is_dir(item.get("is_dir")) or str(item.get("type") or "").strip().lower() == "folder"
    )
    path = str(item.get("path") or item.get("p") or "")
    if not path and name:
        path = f"{str(parent_path or '').rstrip('/')}/{name}"
    if not name and path:
        name = os.path.basename(path) or path

    mtime = None
    try:
        raw_mtime = item.get("te") or item.get("time_edit") or item.get("utime")
        if raw_mtime:
            mtime = str(raw_mtime)
    except (ValueError, TypeError):
        mtime = None

    try:
        parent_id = int(parent_cid)
    except (TypeError, ValueError):
        parent_id = None

    return core.MediaFile(
        file_id=file_id,
        name=name,
        path=path,
        size=size,
        sha1=sha1,
        pick_code=pick_code,
        is_directory=is_directory,
        mtime=mtime,
        parent_id=parent_id,
    )
