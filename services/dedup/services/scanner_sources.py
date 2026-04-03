from __future__ import annotations

from typing import Any, Callable, List, Optional

from . import scanner as core
from .scanner_source_enrich import enrich_media_file
from .scanner_source_filters import should_keep_115_file
from .scanner_source_progress import notify_source_progress
from .scanner_sources_cloud115 import scan_cloud115_source
from .scanner_sources_emby import scan_emby_source

_SPLIT_HELPER_IMPORTS = (
    enrich_media_file,
    should_keep_115_file,
    notify_source_progress,
)


async def scan_cloud115(
    scanner: Any,
    task_id: str,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> List[Any]:
    return await scan_cloud115_source(scanner, task_id, options, progress_callback)


async def scan_emby(
    scanner: Any,
    task_id: str,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> List[Any]:
    return await scan_emby_source(scanner, task_id, options, progress_callback)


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


__all__ = ["scan_cloud115", "scan_emby", "parse_115_item"]
