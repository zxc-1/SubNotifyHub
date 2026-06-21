"""Media filesystem path helpers.

Why this module exists
----------------------
Emby webhook payloads may provide either:
  - a media file path (e.g. .../HEYZO-3700/HEYZO-3700.strm)
  - a folder path (e.g. .../HEYZO-3700)

For adult libraries, posters/NFOs are typically stored *inside the media folder*.
If we treat a folder path as a file path and blindly use `.parent`, we will
search the wrong directory, causing "无海报" / "找不到 NFO".

This module provides a single canonical implementation so all layers agree on
what the "media directory" is.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from core.logging import get_biz_logger_adapter

logger = get_biz_logger_adapter(__name__)


_MEDIA_EXTS = {
    ".mkv",
    ".mp4",
    ".avi",
    ".wmv",
    ".flv",
    ".mov",
    ".m4v",
    ".ts",
    ".m2ts",
    ".strm",
    ".iso",
}


def is_probably_file_path(path: str) -> bool:
    """Heuristic: treat path as file if it ends with a known media extension."""
    try:
        p = Path(str(path or ""))
        suf = p.suffix.lower()
        if suf in _MEDIA_EXTS:
            return True
        # Some rare cases: file with extra suffix (e.g. .mkv.part). We keep it conservative.
        return False
    except Exception as e:
        logger.detail("路径类型判断失败（按目录处理）", 错误=type(e).__name__)
        return False


def resolve_media_dir(path: str) -> Optional[Path]:
    """Resolve the directory that should contain poster/nfo/fanart for the media.

    - If `path` points to an existing directory -> return that directory.
    - Else if it looks like a media file path -> return its parent directory.
    - Else -> treat it as a directory path (even if it does not exist yet).

    Returns None when input is empty or cannot be represented as a Path.
    """
    if not path:
        return None
    try:
        p = Path(str(path).replace("\\", "/")).expanduser()
    except Exception as e:
        logger.fail(
            "解析媒体路径失败：无法将输入路径转换为可用的文件系统路径。建议：检查上游传入的 path 是否为空、包含非法字符或编码异常。",
            path=str(path)[:300],
            err=type(e).__name__,
            exc_info=True,
        )
        return None

    try:
        if p.is_dir():
            return p
    except OSError as e:
        # Permission or IO issue; fall back to heuristic.
        logger.warn_once("路径 is_dir 检测失败（使用启发式）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", 路径=str(p), exc=e)

    if is_probably_file_path(str(p)):
        return p.parent
    return p
