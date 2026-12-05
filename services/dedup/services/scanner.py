"""媒体扫描服务

实现媒体文件扫描、重复检测和任务管理功能。
支持增量扫描模式。

Validates: Requirements 1.1-1.12, 16.1-16.6
"""

from __future__ import annotations

import asyncio
import re
from importlib import import_module
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from core.logging import get_biz_logger_adapter
from core.media_identity import extract_code, is_av_style  # noqa: F401
from core.task_registry import create_task_logged  # noqa: F401

from ..bootstrap import get_artifact_catalog, get_clean_runtime
from ..core.quality_scorer import QualityScorer
from ..models import (
    DuplicateGroup,
    MediaFile,
    ScanOptions,
    ScanTaskStatus,
)
from ..stores.incremental_store import (
    IncrementalScanResult,
    IncrementalStore,
    get_incremental_store,
)
from ..stores.strm_catalog_store import StrmCatalogStore
from ..stores.task_store import TaskStore, get_task_store
from .provenance_resolver import ProvenanceResolver
from .strm_catalog_builder import StrmCatalogBuilder, _normalize_cloud_path

logger = get_biz_logger_adapter(__name__)


def _runtime_account_identity() -> str:
    try:
        from ..bootstrap import get_config_provider

        provider = get_config_provider()
        getter = getattr(provider, "get_cloud115_account_identity", None)
        if callable(getter):
            return str(getter() or "").strip()
    except Exception:
        logger.debug("Unable to resolve the configured 115 account identity", exc_info=True)
    return ""


# 视频文件扩展名
VIDEO_EXTENSIONS = {
    ".mkv",
    ".mp4",
    ".avi",
    ".wmv",
    ".mov",
    ".flv",
    ".m4v",
    ".ts",
    ".m2ts",
    ".webm",
    ".rmvb",
    ".rm",
    ".iso",
    ".bdmv",
}


def is_video_file(filename: str) -> bool:
    """判断是否为视频文件"""
    if not filename:
        return False
    name_lower = filename.lower()
    return any(name_lower.endswith(ext) for ext in VIDEO_EXTENSIONS)


def extract_media_id_from_path(path: str) -> Optional[str]:
    """从路径提取媒体标识（TMDB ID 或番号）

    Args:
        path: 文件路径

    Returns:
        媒体标识，无法提取返回 None
    """
    if not path:
        return None

    # 尝试提取番号（成人内容）
    code = extract_code(path)
    if code:
        return f"code:{code}"

    # 尝试提取 TMDB ID（从路径中的 tmdb-xxx 或 {tmdb-xxx} 格式）
    tmdb_match = re.search(r"\{?tmdb[_-]?(\d+)\}?", path, re.IGNORECASE)
    if tmdb_match:
        return f"tmdb:{tmdb_match.group(1)}"

    # 尝试提取 IMDB ID
    imdb_match = re.search(r"\{?imdb[_-]?(tt\d+)\}?", path, re.IGNORECASE)
    if imdb_match:
        return f"imdb:{imdb_match.group(1)}"

    return None


def _scanner_sources_module():
    return import_module("services.dedup.services.scanner_sources")


def _scanner_collect_module():
    return import_module("services.dedup.services.scanner_collect")


def _scanner_control_module():
    return import_module("services.dedup.services.scanner_control")


def _scanner_finalize_module():
    return import_module("services.dedup.services.scanner_finalize")


def _scanner_grouping_module():
    return import_module("services.dedup.services.scanner_grouping")


def _scanner_progress_module():
    return import_module("services.dedup.services.scanner_progress")


def detect_resolution(path: str) -> Optional[str]:
    """从路径检测分辨率"""
    path_lower = path.lower()
    if "2160p" in path_lower or "4k" in path_lower or "uhd" in path_lower:
        return "4K"
    if "1080p" in path_lower or "1080i" in path_lower:
        return "1080p"
    if "720p" in path_lower:
        return "720p"
    if "480p" in path_lower or re.search(r"(?<![a-z0-9])sd(?![a-z0-9])", path_lower):
        return "480p"
    return None


def detect_codec(path: str) -> Optional[str]:
    """从路径检测编码"""
    path_lower = path.lower()
    if "hevc" in path_lower or "x265" in path_lower or "h265" in path_lower or "h.265" in path_lower:
        return "HEVC"
    if "avc" in path_lower or "x264" in path_lower or "h264" in path_lower or "h.264" in path_lower:
        return "AVC"
    if "vp9" in path_lower:
        return "VP9"
    if "av1" in path_lower:
        return "AV1"
    return None


def detect_source(path: str) -> Optional[str]:
    """从路径检测来源"""
    path_lower = path.lower()
    if "remux" in path_lower:
        return "REMUX"
    if "bluray" in path_lower or "blu-ray" in path_lower:
        return "BluRay"
    if "web-dl" in path_lower or "webdl" in path_lower:
        return "WEB-DL"
    if "webrip" in path_lower:
        return "WEBRip"
    if "hdtv" in path_lower:
        return "HDTV"
    if "dvdrip" in path_lower:
        return "DVDRip"
    return None


def detect_chinese_sub(path: str) -> bool:
    """检测是否有中文字幕"""
    path_lower = path.lower()
    keywords = ["中字", "中文字幕", "简中", "繁中", "chs", "cht", "chinese"]
    return any(kw in path_lower for kw in keywords)


def detect_uncensored(path: str) -> bool:
    """检测是否无码"""
    path_lower = path.lower()
    keywords = ["无码", "uncensored", "破解", "流出", "leaked"]
    return any(kw in path_lower for kw in keywords)


class MediaScanner:
    """媒体扫描服务

    支持：
    - 全量扫描
    - 增量扫描（只扫描新增/修改的文件）
    - 多策略重复检测
    - 暂停/恢复扫描
    - 预估剩余时间
    """

    def __init__(
        self,
        task_store: Optional[TaskStore] = None,
        quality_scorer: Optional[QualityScorer] = None,
        incremental_store: Optional[IncrementalStore] = None,
        strm_catalog_builder: Any | None = None,
        provenance_resolver: Any | None = None,
    ) -> None:
        self._task_store = task_store or get_task_store()
        self._quality_scorer = quality_scorer or QualityScorer()
        self._incremental_store = incremental_store or get_incremental_store()
        self._owned_cloud115_file_ids: set[str] = set()
        self._owned_cloud115_files_by_reference: dict[str, dict[str, Any]] = {}
        self._owned_cloud115_files_by_path: dict[str, dict[str, Any]] = {}
        runtime = get_clean_runtime()
        self._account_identity = str(getattr(runtime, "account_identity", "") or "").strip() if runtime is not None else _runtime_account_identity()
        if strm_catalog_builder is None or provenance_resolver is None:
            catalog = runtime.catalog if runtime is not None else StrmCatalogStore()
            self._strm_catalog_builder = strm_catalog_builder or StrmCatalogBuilder(
                catalog=catalog,
                roots=getattr(runtime, "strm_roots", None) if runtime is not None else None,
                account_identity=self._account_identity,
                ownership_facts=self._ownership_facts_for_target,
                artifact_catalog=get_artifact_catalog,
            )
            self._provenance_resolver = provenance_resolver or ProvenanceResolver(
                catalog=catalog,
                account_identity=self._account_identity,
            )
        else:
            self._strm_catalog_builder = strm_catalog_builder
            self._provenance_resolver = provenance_resolver
        self._running_tasks: Dict[str, asyncio.Task] = {}
        self._cancel_flags: Dict[str, bool] = {}
        self._pause_flags: Dict[str, bool] = {}
        self._pause_events: Dict[str, asyncio.Event] = {}
        # 用于预估时间的统计
        self._scan_stats: Dict[str, Dict[str, Any]] = {}
        # 串行化 start_scan 的“查活跃任务 → 创建”，挡住双击并发起两个任务扫同一库。
        self._start_lock = asyncio.Lock()

    def _ownership_facts_for_target(self, target_url: str) -> dict[str, Any] | None:
        """Authorize only references or exact paths observed in the authenticated 115 scan."""

        try:
            query = parse_qs(urlsplit(str(target_url or "")).query)
        except ValueError:
            return None
        values = query.get("fileId") or query.get("file_id") or []
        reference = str(values[0] if values else "").strip()
        if not self._account_identity:
            return None
        file_facts = self._owned_cloud115_files_by_reference.get(reference) if reference else None
        if file_facts is None and reference.isdecimal() and reference in self._owned_cloud115_file_ids:
            file_facts = {"cloud115_file_id": reference, "cloud115_parent_cid": None}
        if file_facts is None:
            file_facts = self._owned_cloud115_files_by_path.get(_normalize_cloud_path(target_url))
        if file_facts is None:
            return None
        return {
            "ownership_hint": "owned",
            "verified_account_identity": self._account_identity,
            **file_facts,
        }

    async def start_scan(
        self,
        options: ScanOptions,
        progress_callback: Optional[Callable[[ScanTaskStatus], None]] = None,
    ) -> str:
        """启动扫描任务。"""
        return await _scanner_control_module().start_scan(self, options, progress_callback)

    async def get_task_status(self, task_id: str) -> Optional[ScanTaskStatus]:
        """获取任务状态。"""
        return await _scanner_control_module().get_task_status(self, task_id)

    async def cancel_task(self, task_id: str) -> bool:
        """取消任务。"""
        return await _scanner_control_module().cancel_task(self, task_id)

    async def pause_task(self, task_id: str) -> bool:
        """暂停任务。"""
        return await _scanner_control_module().pause_task(self, task_id)

    async def resume_task(self, task_id: str) -> bool:
        """恢复任务。"""
        return await _scanner_control_module().resume_task(self, task_id)

    def get_estimated_remaining_time(self, task_id: str) -> Optional[float]:
        """获取预估剩余时间。"""
        return _scanner_progress_module().get_estimated_remaining_time(self, task_id)

    def _update_estimated_time(
        self,
        task_id: str,
        processed_count: int,
        total_count: int,
    ) -> Optional[float]:
        """更新预估剩余时间。"""
        return _scanner_progress_module().update_estimated_time(self, task_id, processed_count, total_count)

    async def _check_pause(self, task_id: str) -> None:
        """检查并等待暂停状态。"""
        await _scanner_progress_module().check_pause(self, task_id)

    async def get_results(self, task_id: str) -> Optional[List[DuplicateGroup]]:
        """获取扫描结果。"""
        return await _scanner_finalize_module().get_results(self, task_id)

    async def get_duplicate_groups(
        self,
        task_id: Optional[str] = None,
    ) -> Optional[List[DuplicateGroup]]:
        """获取重复组列表。"""
        return await _scanner_finalize_module().get_duplicate_groups(self, task_id=task_id)

    async def get_duplicate_groups_with_task_id(
        self,
        task_id: Optional[str] = None,
    ) -> tuple[Optional[List[DuplicateGroup]], Optional[str]]:
        """获取重复组列表及其所属扫描任务。"""
        return await _scanner_finalize_module().get_duplicate_groups_with_task_id(self, task_id=task_id)

    async def get_last_scan_time(self, target: str) -> Optional[str]:
        """获取上次扫描时间。"""
        return await _scanner_control_module().get_last_scan_time(self, target)

    async def _run_scan(
        self,
        task_id: str,
        options: ScanOptions,
        progress_callback: Optional[Callable[[ScanTaskStatus], None]] = None,
    ) -> None:
        """执行扫描任务。"""
        return await _scanner_finalize_module().run_scan(
            self,
            task_id,
            options,
            progress_callback=progress_callback,
        )

    async def _update_incremental_state(
        self,
        task_id: str,
        target: str,
        files: List[MediaFile],
    ) -> None:
        """更新增量扫描状态。"""
        return await _scanner_collect_module().update_incremental_state(
            self,
            task_id,
            target,
            files,
        )

    async def _collect_files(
        self,
        task_id: str,
        options: ScanOptions,
        progress_callback: Optional[Callable[[ScanTaskStatus], None]] = None,
    ) -> Tuple[List[MediaFile], Optional[IncrementalScanResult]]:
        """收集媒体文件。"""
        return await _scanner_collect_module().collect_files(
            self,
            task_id,
            options,
            progress_callback=progress_callback,
        )

    async def _group_duplicates(
        self,
        task_id: str,
        files: List[MediaFile],
        options: ScanOptions,
        progress_callback: Optional[Callable[[ScanTaskStatus], None]] = None,
    ) -> List[DuplicateGroup]:
        """分组重复文件。"""
        return await _scanner_grouping_module().group_duplicates(
            self,
            task_id,
            files,
            options,
            progress_callback=progress_callback,
        )

    def _create_duplicate_group(
        self,
        files: List[MediaFile],
        match_type: str = "exact",
        is_exact_duplicate: bool = False,
    ) -> DuplicateGroup:
        """创建重复组。"""
        return _scanner_grouping_module().create_duplicate_group(
            self,
            files,
            match_type=match_type,
            is_exact_duplicate=is_exact_duplicate,
        )

    def _extract_media_title(self, files: List[MediaFile]) -> str:
        """从文件列表提取媒体标题。"""
        return _scanner_grouping_module().extract_media_title(self, files)

    async def _scan_cloud115(
        self,
        task_id: str,
        options: ScanOptions,
        progress_callback: Optional[Callable[[ScanTaskStatus], None]] = None,
    ) -> List[MediaFile]:
        """扫描 115 网盘文件。"""
        return await _scanner_sources_module().scan_cloud115(
            self,
            task_id,
            options,
            progress_callback=progress_callback,
        )

    async def _scan_emby(
        self,
        task_id: str,
        options: ScanOptions,
        progress_callback: Optional[Callable[[ScanTaskStatus], None]] = None,
    ) -> List[MediaFile]:
        """扫描 Emby 媒体库。"""
        return await _scanner_sources_module().scan_emby(
            self,
            task_id,
            options,
            progress_callback=progress_callback,
        )

    def _parse_115_item(self, item: dict, parent_cid: int = 0) -> MediaFile:
        """解析 115 API 返回的文件项。"""
        return _scanner_sources_module().parse_115_item(self, item, parent_cid=parent_cid)


# 全局单例
_media_scanner: Optional[MediaScanner] = None


def get_media_scanner() -> MediaScanner:
    """获取全局媒体扫描器实例"""
    global _media_scanner
    if _media_scanner is None:
        _media_scanner = MediaScanner()
    return _media_scanner


def reset_media_scanner() -> None:
    """Cancel scans bound to an old credential snapshot and drop the singleton."""

    global _media_scanner
    scanner = _media_scanner
    _media_scanner = None
    if scanner is None:
        return

    running_tasks = getattr(scanner, "_running_tasks", None)
    if not isinstance(running_tasks, dict):
        return
    cancel_flags = getattr(scanner, "_cancel_flags", None)
    pause_events = getattr(scanner, "_pause_events", None)
    for task_id, task in list(running_tasks.items()):
        done = getattr(task, "done", None)
        try:
            is_done = bool(done()) if callable(done) else False
        except Exception:
            is_done = False
        if is_done:
            continue
        if isinstance(cancel_flags, dict):
            cancel_flags[task_id] = True
        pause_event = pause_events.get(task_id) if isinstance(pause_events, dict) else None
        if pause_event is not None:
            setter = getattr(pause_event, "set", None)
            if callable(setter):
                setter()
        cancel = getattr(task, "cancel", None)
        if callable(cancel):
            cancel()
