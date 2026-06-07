from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from core.logging import get_biz_logger_adapter

logger = get_biz_logger_adapter(__name__)


def _cache_files(cache_dir: Path) -> list[Path]:
    return [p for p in cache_dir.glob("*") if p.is_file() and not p.name.endswith(".meta.json")]


def _remove_meta(meta_path_for_stem: Callable[[str], Path], stem: str) -> None:
    try:
        meta_path_for_stem(stem).unlink(missing_ok=True)
    except Exception as e:
        logger.warn_once("海报缓存：删除文件 meta 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)


def _remove_cached_file(p: Path, meta_path_for_stem: Callable[[str], Path], *, size: int = 0) -> int:
    try:
        p.unlink(missing_ok=True)
        _remove_meta(meta_path_for_stem, p.stem)
        return size
    except Exception as e:
        logger.warn_once("海报缓存：删除文件 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return 0


def _evict_by_age(
    files: list[Path],
    *,
    now: float,
    max_age: float,
    meta_path_for_stem: Callable[[str], Path],
) -> None:
    for p in list(files):
        try:
            age = now - p.stat().st_mtime
            if age > max_age:
                _remove_cached_file(p, meta_path_for_stem)
        except Exception as e:
            logger.warn_once("海报缓存：清理/淘汰 age loop suppressed。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            continue


def _sort_oldest_first(files: list[Path]) -> list[Path]:
    files.sort(key=lambda x: x.stat().st_mtime)
    return files


def _file_sizes(files: list[Path]) -> tuple[list[tuple[Path, int]], int]:
    sizes: list[tuple[Path, int]] = []
    total = 0
    for p in files:
        try:
            size = p.stat().st_size
        except (OSError, PermissionError) as e:
            logger.detail(f"文件大小读取失败 - 文件={p.name}, 原因={type(e).__name__}")
            size = 0
        sizes.append((p, size))
        total += size
    return sizes, total


def _evict_by_size(
    files: list[Path],
    *,
    max_total_bytes: int,
    meta_path_for_stem: Callable[[str], Path],
) -> None:
    sizes, total = _file_sizes(files)
    idx = 0
    while total > max_total_bytes and idx < len(sizes):
        p, size = sizes[idx]
        idx += 1
        total -= _remove_cached_file(p, meta_path_for_stem, size=size)


def _evict_by_count(
    files: list[Path],
    *,
    max_files: int,
    meta_path_for_stem: Callable[[str], Path],
) -> None:
    if len(files) <= max_files:
        return
    for p in _sort_oldest_first(files)[: max(0, len(files) - max_files)]:
        _remove_cached_file(p, meta_path_for_stem)


def evict_cache(
    *,
    cache_dir: Path,
    max_age_days: int,
    max_total_mb: int,
    max_files: int,
    meta_path_for_stem: Callable[[str], Path],
) -> None:
    """Best-effort eviction based on age, count, and total size.

    This function never raises; it is safe to call from runtime code.
    """
    try:
        files = _cache_files(cache_dir)
        if not files:
            return

        now = datetime.now(timezone.utc).timestamp()
        max_age = float(max_age_days) * 86400.0

        _evict_by_age(files, now=now, max_age=max_age, meta_path_for_stem=meta_path_for_stem)

        files = _cache_files(cache_dir)
        if not files:
            return

        files = _sort_oldest_first(files)

        max_total_bytes = int(max_total_mb) * 1024 * 1024
        _evict_by_size(files, max_total_bytes=max_total_bytes, meta_path_for_stem=meta_path_for_stem)

        files = _cache_files(cache_dir)
        _evict_by_count(files, max_files=int(max_files), meta_path_for_stem=meta_path_for_stem)
    except Exception as e:
        logger.warn_once("海报缓存：清理/淘汰 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
