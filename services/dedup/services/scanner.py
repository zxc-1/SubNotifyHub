"""媒体扫描服务

实现媒体文件扫描、重复检测和任务管理功能。
支持增量扫描模式。

Validates: Requirements 1.1-1.12, 16.1-16.6
"""

from __future__ import annotations
from core.task_registry import create_task_logged

import asyncio
import re
import uuid
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Literal, Optional, Set, Tuple

from core.logging import get_biz_logger_adapter
from core.media_identity import extract_code, is_av_style, normalize_path

from ..models import (
    DuplicateGroup,
    MediaFile,
    ScanOptions,
    ScanTaskStatus,
)
from ..stores.task_store import TaskStore, get_task_store
from ..stores.incremental_store import (
    IncrementalStore,
    IncrementalScanResult,
    get_incremental_store,
)
from ..core.quality_scorer import QualityScorer

logger = get_biz_logger_adapter(__name__)

# 视频文件扩展名
VIDEO_EXTENSIONS = {
    ".mkv", ".mp4", ".avi", ".wmv", ".mov", ".flv",
    ".m4v", ".ts", ".m2ts", ".webm", ".rmvb", ".rm",
    ".iso", ".bdmv",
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
    tmdb_match = re.search(r'\{?tmdb[_-]?(\d+)\}?', path, re.IGNORECASE)
    if tmdb_match:
        return f"tmdb:{tmdb_match.group(1)}"
    
    # 尝试提取 IMDB ID
    imdb_match = re.search(r'\{?imdb[_-]?(tt\d+)\}?', path, re.IGNORECASE)
    if imdb_match:
        return f"imdb:{imdb_match.group(1)}"
    
    return None


def detect_resolution(path: str) -> Optional[str]:
    """从路径检测分辨率"""
    path_lower = path.lower()
    if "2160p" in path_lower or "4k" in path_lower or "uhd" in path_lower:
        return "4K"
    if "1080p" in path_lower or "1080i" in path_lower:
        return "1080p"
    if "720p" in path_lower:
        return "720p"
    if "480p" in path_lower or "sd" in path_lower:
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
    ) -> None:
        self._task_store = task_store or get_task_store()
        self._quality_scorer = quality_scorer or QualityScorer()
        self._incremental_store = incremental_store or get_incremental_store()
        self._running_tasks: Dict[str, asyncio.Task] = {}
        self._cancel_flags: Dict[str, bool] = {}
        self._pause_flags: Dict[str, bool] = {}
        self._pause_events: Dict[str, asyncio.Event] = {}
        # 用于预估时间的统计
        self._scan_stats: Dict[str, Dict[str, Any]] = {}
    
    async def start_scan(
        self,
        options: ScanOptions,
        progress_callback: Optional[Callable[[ScanTaskStatus], None]] = None,
    ) -> str:
        """启动扫描任务
        
        Args:
            options: 扫描选项
            progress_callback: 进度回调函数
            
        Returns:
            任务 ID
        """
        # 创建任务
        task = await self._task_store.create_task(
            scan_target=options.scan_target,
            scan_paths=options.scan_paths,
        )
        task_id = task.task_id
        
        # 初始化取消标志
        self._cancel_flags[task_id] = False
        self._pause_flags[task_id] = False
        self._pause_events[task_id] = asyncio.Event()
        self._pause_events[task_id].set()  # 初始为非暂停状态
        self._scan_stats[task_id] = {
            "start_time": time.perf_counter(),
            "processed_count": 0,
            "total_count": 0,
            "estimated_remaining_seconds": None,
        }
        
        # 启动后台任务
        async_task = create_task_logged(
            self._run_scan(task_id, options, progress_callback),
            name=f"dedup_scan:{task_id}",
            log=logger,
        )
        self._running_tasks[task_id] = async_task
        
        return task_id
    
    async def get_task_status(self, task_id: str) -> Optional[ScanTaskStatus]:
        """获取任务状态
        
        Args:
            task_id: 任务 ID
            
        Returns:
            任务状态
        """
        return await self._task_store.get_task(task_id)
    
    async def cancel_task(self, task_id: str) -> bool:
        """取消任务
        
        Args:
            task_id: 任务 ID
            
        Returns:
            是否成功取消
        """
        task = await self._task_store.get_task(task_id)
        if task is None:
            return False
        
        if task.status not in ("pending", "running", "paused"):
            return False
        
        # 设置取消标志
        self._cancel_flags[task_id] = True
        
        # 如果任务暂停中，先恢复以便能够取消
        if task_id in self._pause_events:
            self._pause_events[task_id].set()
        
        # 取消 asyncio 任务
        async_task = self._running_tasks.get(task_id)
        if async_task and not async_task.done():
            async_task.cancel()
        
        # 更新任务状态
        await self._task_store.cancel_task(task_id)
        
        return True
    
    async def pause_task(self, task_id: str) -> bool:
        """暂停任务
        
        Args:
            task_id: 任务 ID
            
        Returns:
            是否成功暂停
            
        Validates: Requirement 28.5
        """
        task = await self._task_store.get_task(task_id)
        if task is None:
            return False
        
        if task.status != "running":
            return False
        
        # 设置暂停标志
        self._pause_flags[task_id] = True
        if task_id in self._pause_events:
            self._pause_events[task_id].clear()  # 阻塞等待
        
        # 更新任务状态
        await self._task_store.update_task(task_id, status="paused")
        
        logger.info("✅ 扫描任务已暂停 - 任务ID=%s", task_id)
        return True
    
    async def resume_task(self, task_id: str) -> bool:
        """恢复任务
        
        Args:
            task_id: 任务 ID
            
        Returns:
            是否成功恢复
            
        Validates: Requirement 28.5
        """
        task = await self._task_store.get_task(task_id)
        if task is None:
            return False
        
        if task.status != "paused":
            return False
        
        # 清除暂停标志
        self._pause_flags[task_id] = False
        if task_id in self._pause_events:
            self._pause_events[task_id].set()  # 解除阻塞
        
        # 更新任务状态
        await self._task_store.update_task(task_id, status="running")
        
        logger.info("✅ 扫描任务已恢复 - 任务ID=%s", task_id)
        return True
    
    def get_estimated_remaining_time(self, task_id: str) -> Optional[float]:
        """获取预估剩余时间
        
        Args:
            task_id: 任务 ID
            
        Returns:
            预估剩余秒数，无法计算返回 None
            
        Validates: Requirement 28.6
        """
        stats = self._scan_stats.get(task_id)
        if not stats:
            return None
        
        return stats.get("estimated_remaining_seconds")
    
    def _update_estimated_time(
        self,
        task_id: str,
        processed_count: int,
        total_count: int,
    ) -> Optional[float]:
        """更新预估剩余时间
        
        Args:
            task_id: 任务 ID
            processed_count: 已处理数量
            total_count: 总数量
            
        Returns:
            预估剩余秒数
            
        Validates: Requirement 28.6
        """
        stats = self._scan_stats.get(task_id)
        if not stats or total_count <= 0 or processed_count <= 0:
            return None
        
        start_time = stats.get("start_time")
        if not start_time:
            return None
        
        elapsed = float(time.perf_counter() - float(start_time))
        if elapsed <= 0:
            return None
        
        # 计算处理速度（每秒处理数量）
        speed = processed_count / elapsed
        if speed <= 0:
            return None
        
        # 计算剩余数量和时间
        remaining_count = total_count - processed_count
        estimated_remaining = remaining_count / speed
        
        # 更新统计
        stats["processed_count"] = processed_count
        stats["total_count"] = total_count
        stats["estimated_remaining_seconds"] = estimated_remaining
        
        return estimated_remaining
    
    async def _check_pause(self, task_id: str) -> None:
        """检查并等待暂停状态
        
        Args:
            task_id: 任务 ID
        """
        if task_id in self._pause_events:
            await self._pause_events[task_id].wait()
    
    async def get_results(self, task_id: str) -> Optional[List[DuplicateGroup]]:
        """获取扫描结果
        
        Args:
            task_id: 任务 ID
            
        Returns:
            重复组列表
        """
        return await self._task_store.get_results(task_id)
    
    async def get_duplicate_groups(
        self,
        task_id: Optional[str] = None,
    ) -> Optional[List[DuplicateGroup]]:
        """获取重复组列表
        
        如果未指定 task_id，返回最近一次扫描的结果。
        
        Args:
            task_id: 任务 ID，可选
            
        Returns:
            重复组列表，无结果返回 None
        """
        if task_id:
            return await self._task_store.get_results(task_id)
        
        # 获取最近一次完成的任务
        latest_task = await self._task_store.get_latest_completed_task()
        if latest_task:
            return await self._task_store.get_results(latest_task.task_id)
        
        return None
    
    async def get_last_scan_time(self, target: str) -> Optional[str]:
        """获取上次扫描时间
        
        Args:
            target: 扫描目标 ("115", "emby", "all")
            
        Returns:
            上次扫描时间（ISO 8601 格式），无记录返回 None
        """
        return await self._incremental_store.get_last_scan_time(target)

    async def _run_scan(
        self,
        task_id: str,
        options: ScanOptions,
        progress_callback: Optional[Callable[[ScanTaskStatus], None]] = None,
    ) -> None:
        """执行扫描任务
        
        支持全量扫描和增量扫描两种模式：
        - 全量扫描：扫描所有文件
        - 增量扫描：只扫描新增/修改的文件
        
        Args:
            task_id: 任务 ID
            options: 扫描选项
            progress_callback: 进度回调
        """
        try:
            # 标记任务开始
            await self._task_store.start_task(task_id)
            
            # 收集文件（支持增量模式）
            files, incremental_result = await self._collect_files(task_id, options, progress_callback)
            
            if self._cancel_flags.get(task_id):
                return
            
            # 增量扫描时记录统计信息
            if options.incremental and incremental_result:
                logger.detail(
                    "增量扫描统计 - 新增=%d 修改=%d 已存在=%d 已删除=%d",
                    incremental_result.total_new,
                    incremental_result.total_modified,
                    incremental_result.total_existing,
                    incremental_result.total_deleted,
                )
            
            # 分组重复文件
            groups = await self._group_duplicates(task_id, files, options, progress_callback)
            
            if self._cancel_flags.get(task_id):
                return
            
            # 计算统计信息
            total_groups = len(groups)
            total_files = sum(g.file_count for g in groups)
            total_reclaimable = sum(g.reclaimable_size for g in groups)
            
            # 保存结果
            await self._task_store.set_results(task_id, groups)
            
            # 更新增量扫描状态（保存本次扫描的文件状态）
            await self._update_incremental_state(task_id, options.target, files)
            
            # 标记任务完成
            await self._task_store.complete_task(
                task_id,
                duplicate_groups=total_groups,
                duplicate_files=total_files,
                reclaimable_size=total_reclaimable,
            )
            
            # 回调通知
            if progress_callback:
                task = await self._task_store.get_task(task_id)
                if task:
                    progress_callback(task)
                    
        except asyncio.CancelledError:
            logger.warning("扫描任务已取消 - 任务ID=%s", task_id)
            await self._task_store.cancel_task(task_id)
        except Exception as e:
            logger.fail("扫描任务失败 - 任务ID=%s 错误=%s", task_id, str(e), exc_info=True)
            await self._task_store.fail_task(task_id, str(e))
        finally:
            # 清理
            self._running_tasks.pop(task_id, None)
            self._cancel_flags.pop(task_id, None)
            self._pause_flags.pop(task_id, None)
            self._pause_events.pop(task_id, None)
            self._scan_stats.pop(task_id, None)
    
    async def _update_incremental_state(
        self,
        task_id: str,
        target: str,
        files: List[MediaFile],
    ) -> None:
        """更新增量扫描状态
        
        Args:
            task_id: 任务 ID
            target: 扫描目标
            files: 扫描到的文件列表
        """
        # 转换为增量存储需要的格式
        file_dicts = [
            {
                "file_id": f.file_id,
                "path": f.path,
                "size": f.size,
                "sha1": f.sha1,
                "mtime": f.mtime,
            }
            for f in files
        ]
        
        await self._incremental_store.update_scan_state(
            target=target,
            task_id=task_id,
            files=file_dicts,
        )
    
    async def _collect_files(
        self,
        task_id: str,
        options: ScanOptions,
        progress_callback: Optional[Callable[[ScanTaskStatus], None]] = None,
    ) -> Tuple[List[MediaFile], Optional[IncrementalScanResult]]:
        """收集媒体文件
        
        支持增量扫描模式：
        - 全量扫描：返回所有文件
        - 增量扫描：比较文件变化，标记为新增/修改/已存在
        
        Args:
            task_id: 任务 ID
            options: 扫描选项
            progress_callback: 进度回调
            
        Returns:
            (媒体文件列表, 增量扫描结果)
        """
        files: List[MediaFile] = []
        incremental_result: Optional[IncrementalScanResult] = None
        
        # 根据扫描目标收集文件
        target = options.target.lower() if options.target else "all"
        
        if target in ("115", "all"):
            # 从 115 网盘扫描文件
            cloud115_files = await self._scan_cloud115(task_id, options, progress_callback)
            files.extend(cloud115_files)
        
        if target in ("emby", "all"):
            # 从 Emby 扫描文件
            emby_files = await self._scan_emby(task_id, options, progress_callback)
            files.extend(emby_files)
        
        # 如果启用增量扫描，比较文件变化
        if options.incremental and files:
            # 转换为增量存储需要的格式
            current_files = [
                {
                    "file_id": f.file_id,
                    "path": f.path,
                    "size": f.size,
                    "sha1": f.sha1,
                    "mtime": f.mtime,
                }
                for f in files
            ]
            
            # 比较文件变化
            incremental_result = await self._incremental_store.compare_files(
                target=options.target,
                current_files=current_files,
            )
            
            # 标记文件状态
            changed_ids = set(incremental_result.new_files + incremental_result.modified_files)
            for f in files:
                if f.file_id in incremental_result.new_files:
                    f.file_status = "new"
                elif f.file_id in incremental_result.modified_files:
                    f.file_status = "modified"
                else:
                    f.file_status = "existing"
            
            # 增量模式下只处理新增和修改的文件
            files = [f for f in files if f.file_id in changed_ids]
            
            logger.detail(
                "增量扫描 - 需处理文件数=%d (新增=%d, 修改=%d)",
                len(files),
                incremental_result.total_new,
                incremental_result.total_modified,
            )

        # 更新进度
        await self._task_store.update_task(
            task_id,
            progress=50.0,
            scanned_count=len(files),
            total_count=len(files),
            current_path="扫描完成",
        )
        
        if progress_callback:
            task = await self._task_store.get_task(task_id)
            if task:
                progress_callback(task)
        
        return files, incremental_result
    
    async def _group_duplicates(
        self,
        task_id: str,
        files: List[MediaFile],
        options: ScanOptions,
        progress_callback: Optional[Callable[[ScanTaskStatus], None]] = None,
    ) -> List[DuplicateGroup]:
        """分组重复文件
        
        使用多策略匹配：
        1. SHA1 精确匹配（最高优先级）
        2. TMDB ID / 番号匹配
        3. 文件名相似度匹配（可选）
        
        Args:
            task_id: 任务 ID
            files: 媒体文件列表
            options: 扫描选项
            progress_callback: 进度回调
            
        Returns:
            重复组列表
        """
        if not files:
            return []
        
        groups: List[DuplicateGroup] = []
        
        # 按 SHA1 分组（精确匹配）
        sha1_groups: Dict[str, List[MediaFile]] = {}
        remaining_files: List[MediaFile] = []
        
        for f in files:
            if f.sha1:
                sha1_groups.setdefault(f.sha1, []).append(f)
            else:
                remaining_files.append(f)
        
        # 处理 SHA1 重复组
        for sha1, group_files in sha1_groups.items():
            if len(group_files) >= 2:
                group = self._create_duplicate_group(
                    group_files,
                    match_type="exact",
                    is_exact_duplicate=True,
                )
                groups.append(group)
            else:
                remaining_files.extend(group_files)
        
        # 按媒体 ID 分组（TMDB ID / 番号）
        media_id_groups: Dict[str, List[MediaFile]] = {}
        still_remaining: List[MediaFile] = []
        
        for f in remaining_files:
            media_id = f.media_id or extract_media_id_from_path(f.path)
            if media_id:
                media_id_groups.setdefault(media_id, []).append(f)
            else:
                still_remaining.append(f)
        
        # 处理媒体 ID 重复组
        for media_id, group_files in media_id_groups.items():
            if len(group_files) >= 2:
                group = self._create_duplicate_group(
                    group_files,
                    match_type="media_id",
                    is_exact_duplicate=False,
                )
                groups.append(group)
        
        # 更新进度
        await self._task_store.update_task(
            task_id,
            progress=90.0,
            current_path="分组完成",
        )
        
        if progress_callback:
            task = await self._task_store.get_task(task_id)
            if task:
                progress_callback(task)
        
        return groups
    
    def _create_duplicate_group(
        self,
        files: List[MediaFile],
        match_type: str = "exact",
        is_exact_duplicate: bool = False,
    ) -> DuplicateGroup:
        """创建重复组
        
        Args:
            files: 文件列表
            match_type: 匹配类型
            is_exact_duplicate: 是否精确重复
            
        Returns:
            重复组
        """
        # 计算质量评分
        scored_files = []
        for f in files:
            is_adult = f.is_adult or is_av_style(f.path, f.name)
            f.is_adult = is_adult
            score, _ = self._quality_scorer.score(f)
            f.quality_score = score
            scored_files.append(f)
        
        # 创建临时组用于推荐
        temp_group = DuplicateGroup(
            group_id=str(uuid.uuid4()),
            media_title="",
            media_id="",
            media_type="movie",
            files=scored_files,
        )
        
        # 推荐保留版本
        recommended = self._quality_scorer.recommend_keep(temp_group)
        for f in scored_files:
            f.is_recommended = (f.file_id == recommended.file_id)
        
        # 计算统计信息
        total_size = sum(f.size for f in scored_files)
        reclaimable_size = total_size - recommended.size
        
        # 提取媒体标题
        media_title = self._extract_media_title(scored_files)
        media_id = scored_files[0].media_id or extract_media_id_from_path(scored_files[0].path) or ""
        media_type = "adult" if scored_files[0].is_adult else "movie"
        
        return DuplicateGroup(
            group_id=str(uuid.uuid4()),
            media_title=media_title,
            media_id=media_id,
            media_type=media_type,
            file_count=len(scored_files),
            total_size=total_size,
            reclaimable_size=reclaimable_size,
            files=scored_files,
            recommended_file_id=recommended.file_id,
            match_type=match_type,
            is_exact_duplicate=is_exact_duplicate,
        )
    
    def _extract_media_title(self, files: List[MediaFile]) -> str:
        """从文件列表提取媒体标题"""
        if not files:
            return "未知"
        
        # 优先使用第一个文件的名称
        first_file = files[0]
        name = first_file.name or ""
        
        # 去除扩展名
        if "." in name:
            name = name.rsplit(".", 1)[0]
        
        # 去除常见标记
        patterns = [
            r'\[.*?\]',  # [xxx]
            r'\(.*?\)',  # (xxx)
            r'\{.*?\}',  # {xxx}
            r'\.(?:mkv|mp4|avi|wmv|mov|flv|m4v|ts|m2ts|webm|rmvb|rm|iso|bdmv)',
        ]
        for pattern in patterns:
            name = re.sub(pattern, '', name, flags=re.IGNORECASE)
        
        return name.strip() or "未知"
    
    async def _scan_cloud115(
        self,
        task_id: str,
        options: ScanOptions,
        progress_callback: Optional[Callable[[ScanTaskStatus], None]] = None,
    ) -> List[MediaFile]:
        """扫描 115 网盘文件
        
        Args:
            task_id: 任务 ID
            options: 扫描选项
            progress_callback: 进度回调
            
        Returns:
            媒体文件列表
        """
        files: List[MediaFile] = []
        
        try:
            # 获取 115 客户端
            from ..factory import get_cloud115_client
            client = get_cloud115_client()
            
            if client is None:
                logger.warning("115 客户端未配置，跳过 115 扫描")
                return files
            
            logger.detail("开始扫描 115 网盘 - 任务ID=%s", task_id)
            
            # 确定扫描起始目录
            # 优先使用 scope_cid（由前端目录树选择），其次才是 path_filter（字符串包含匹配）。
            start_cid = 0  # 默认根目录
            try:
                if getattr(options, "scope_cid", None) is not None:
                    start_cid = int(getattr(options, "scope_cid"))
            except (ValueError, TypeError):
                start_cid = 0

            if start_cid == 0 and options.scan_paths:
                # 兼容旧 schema：如果指定了路径，理论上可以解析为 cid。
                # 目前未实现“路径->cid”映射，保持行为不变。
                pass
            
            # 递归扫描目录
            directories_to_scan = [start_cid]
            scanned_count = 0
            
            while directories_to_scan:
                # 检查取消标志
                if self._cancel_flags.get(task_id):
                    logger.warning("扫描任务已取消 - 任务ID=%s", task_id)
                    break
                
                # 检查暂停
                await self._check_pause(task_id)
                
                current_cid = directories_to_scan.pop(0)
                offset = 0
                
                while True:
                    try:
                        # 获取目录内容
                        resp = await client.fs_list_folders(
                            cid=current_cid,
                            offset=offset,
                            limit=1000,
                        )
                        
                        items = resp.get("data", [])
                        if isinstance(items, dict):
                            items = items.get("data", [])
                        
                        if not items:
                            break
                        
                        for item in items:
                            # 解析文件信息
                            file_info = self._parse_115_item(item, current_cid)
                            
                            if file_info.is_directory:
                                # 添加子目录到扫描队列
                                if options.recursive:
                                    # 若指定了 path_filter，则尽量在目录层面剪枝，避免全盘遍历
                                    if options.path_filter and (not file_info.path or options.path_filter not in file_info.path):
                                        continue
                                    try:
                                        child_cid = int(file_info.file_id)
                                        directories_to_scan.append(child_cid)
                                    except (ValueError, TypeError):
                                        pass
                            else:
                                # 检查是否为视频文件
                                if options.video_only and not is_video_file(file_info.name):
                                    continue
                                
                                # 检查路径过滤
                                if options.path_filter:
                                    if options.path_filter not in file_info.path:
                                        continue
                                
                                # 提取媒体信息
                                file_info.resolution = detect_resolution(file_info.path)
                                file_info.codec = detect_codec(file_info.path)
                                file_info.source = detect_source(file_info.path)
                                file_info.has_chinese_sub = detect_chinese_sub(file_info.path)
                                file_info.is_uncensored = detect_uncensored(file_info.path)
                                file_info.media_id = extract_media_id_from_path(file_info.path)
                                
                                files.append(file_info)
                                scanned_count += 1
                                
                                # 更新进度
                                if scanned_count % 100 == 0:
                                    await self._task_store.update_task(
                                        task_id,
                                        progress=min(45.0, scanned_count / 100),
                                        scanned_count=scanned_count,
                                        current_path=file_info.path[:50] if file_info.path else file_info.name,
                                    )
                                    
                                    if progress_callback:
                                        task = await self._task_store.get_task(task_id)
                                        if task:
                                            progress_callback(task)
                        
                        # 检查是否还有更多
                        if len(items) < 1000:
                            break
                        
                        offset += 1000
                        
                    except Exception as e:
                        logger.warning("扫描目录失败 - cid=%s 错误=%s", current_cid, str(e))
                        break
            
            logger.info("✅ 115 扫描完成 - 任务ID=%s 文件数=%d", task_id, len(files))
            
        except Exception as e:
            logger.fail("115 扫描失败 - 任务ID=%s 错误=%s", task_id, str(e), exc_info=True)
        
        return files

    async def _scan_emby(
        self,
        task_id: str,
        options: ScanOptions,
        progress_callback: Optional[Callable[[ScanTaskStatus], None]] = None,
    ) -> List[MediaFile]:
        """扫描 Emby 媒体库（尽力而为）

        说明：Emby API 通常不提供 SHA1，因此此扫描主要用于基于路径/大小/媒体ID的去重逻辑，
        不保证能覆盖“完全相同文件”的 SHA1 匹配。
        """
        files: List[MediaFile] = []
        try:
            from settings.runtime import get_settings
            from core.http import get_http_client
            import os

            s = get_settings()
            base = str(getattr(s, 'EMBY_BASE_URL', '') or '').strip().rstrip('/')
            api_key = str(getattr(s, 'EMBY_API_KEY', '') or '').strip()
            if not base or not api_key:
                logger.warning('Emby 未配置，跳过 Emby 扫描')
                return files

            http = await get_http_client()

            # Optional: restrict to a specific library (VirtualFolder) by name.
            # This is much more user-friendly than asking for raw filesystem paths.
            lib_name = str(getattr(options, "emby_library", "") or "").strip()
            lib_locations: list[str] = []
            lib_parent_id: str | None = None
            if lib_name:
                try:
                    vf_url = f"{base}/Library/VirtualFolders"
                    vf = await http.get(vf_url, params={"api_key": api_key}, timeout=30.0)
                    if int(vf.status_code) < 400:
                        libs = vf.json() or []
                        for lib in libs or []:
                            if not isinstance(lib, dict):
                                continue
                            name = str(lib.get("Name") or "").strip()
                            if not name:
                                continue
                            if name.lower() == lib_name.lower():
                                locs = lib.get("Locations") or []
                                if isinstance(locs, list):
                                    lib_locations = [str(x).strip() for x in locs if str(x).strip()]
                                pid = str(lib.get("ItemId") or lib.get("Id") or "").strip()
                                lib_parent_id = pid or None
                                break
                except Exception:
                    # best-effort; fall back to no restriction
                    lib_locations = []
                    lib_parent_id = None

            logger.detail('开始扫描 Emby - 任务ID=%s', task_id)
            start = 0
            limit = 200
            scanned = 0

            include_types = 'Movie,Episode,Video'
            while True:
                if self._cancel_flags.get(task_id):
                    logger.warning('扫描任务已取消 - 任务ID=%s', task_id)
                    break
                await self._check_pause(task_id)

                url = f"{base}/Items"
                params = {
                    'api_key': api_key,
                    'Recursive': 'true',
                    'IncludeItemTypes': include_types,
                    'Fields': 'MediaSources,Path,ProviderIds,SeriesName,IndexNumber,ParentIndexNumber,SeriesId',
                    'StartIndex': start,
                    'Limit': limit,
                }
                # Prefer server-side restriction if a parent id is available.
                if lib_parent_id:
                    params['ParentId'] = lib_parent_id
                resp = await http.get(url, params=params, timeout=60.0)
                if int(resp.status_code) >= 400:
                    logger.warning('获取 Emby Items 失败 - 状态码=%d', resp.status_code)
                    break

                payload = resp.json() or {}
                items = payload.get('Items') or []
                if not items:
                    break

                for it in items:
                    if not isinstance(it, dict):
                        continue
                    it_id = str(it.get('Id') or it.get('id') or '').strip()
                    if not it_id:
                        continue

                    # Prefer media source path/size
                    media_sources = it.get('MediaSources') or []
                    if not media_sources:
                        # Fallback to item.Path with unknown size
                        media_sources = [{'Path': it.get('Path'), 'Size': 0}]

                    for ms in media_sources:
                        path = str(ms.get('Path') or it.get('Path') or '').strip()
                        if not path:
                            continue

                        # Library restriction (client-side fallback).
                        # If VirtualFolders provides Locations but no usable ParentId,
                        # filter by path prefix to avoid scanning unrelated libraries.
                        if lib_locations and not lib_parent_id:
                            try:
                                p0 = path.replace('\\', '/').lower()
                                ok = False
                                for loc in lib_locations:
                                    if not loc:
                                        continue
                                    l0 = str(loc).replace('\\', '/').lower()
                                    if p0.startswith(l0):
                                        ok = True
                                        break
                                if not ok:
                                    continue
                            except Exception:
                                pass

                        # path filter
                        if options.path_filter and options.path_filter not in path:
                            continue

                        name = os.path.basename(path)
                        if options.video_only and not is_video_file(name):
                            continue

                        try:
                            size = int(ms.get('Size') or 0)
                        except Exception:
                            size = 0

                        f = MediaFile(
                            file_id=f"emby:{it_id}",
                            path=path,
                            name=name or path,
                            size=size,
                            sha1=None,
                            data_source='emby',
                            is_directory=False,
                        )

                        # 提取媒体信息（尽量复用现有解析）
                        f.resolution = detect_resolution(path)
                        f.codec = detect_codec(path)
                        f.source = detect_source(path)
                        f.has_chinese_sub = detect_chinese_sub(path)
                        f.is_uncensored = detect_uncensored(path)
                        f.media_id = extract_media_id_from_path(path)

                        files.append(f)
                        scanned += 1

                        if scanned % 200 == 0:
                            await self._task_store.update_task(
                                task_id,
                                progress=min(45.0, scanned / 200),
                                scanned_count=scanned,
                                current_path=path[:50],
                            )
                            if progress_callback:
                                task = await self._task_store.get_task(task_id)
                                if task:
                                    progress_callback(task)

                start += len(items)
                total_count = int(payload.get('TotalRecordCount') or 0)
                if total_count and start >= total_count:
                    break
                if len(items) < limit:
                    break

            logger.info('✅ Emby 扫描完成 - 任务ID=%s 文件数=%d', task_id, len(files))

        except Exception as e:
            logger.fail('Emby 扫描失败 - 任务ID=%s 错误=%s', task_id, str(e), exc_info=True)

        return files

    def _parse_115_item(self, item: dict, parent_cid: int = 0) -> MediaFile:
        """解析 115 API 返回的文件项
        
        Args:
            item: 115 API 返回的文件项
            parent_cid: 父目录 ID
            
        Returns:
            MediaFile 对象
        """
        # 文件 ID
        file_id = str(
            item.get("fid")
            or item.get("file_id")
            or item.get("id")
            or item.get("cid")  # 目录使用 cid
            or ""
        )
        
        # 文件名
        name = str(
            item.get("n")
            or item.get("file_name")
            or item.get("name")
            or ""
        )
        
        # 文件大小
        size = 0
        try:
            size = int(item.get("s") or item.get("size") or item.get("file_size") or 0)
        except (ValueError, TypeError):
            pass
        
        # SHA1
        sha1 = str(item.get("sha") or item.get("sha1") or "")
        
        # Pick code
        pick_code = str(item.get("pick_code") or item.get("pc") or "")
        
        # 判断是否为目录
        is_directory = bool(
            (item.get("cid") and not item.get("fid"))
            or item.get("is_dir")
            or item.get("type") == "folder"
        )
        
        # 路径
        path = str(item.get("path") or item.get("p") or "")
        if not path and name:
            path = f"/{name}"
        
        # 修改时间
        mtime = None
        try:
            te = item.get("te") or item.get("time_edit") or item.get("utime")
            if te:
                mtime = str(te)
        except (ValueError, TypeError):
            pass
        
        return MediaFile(
            file_id=file_id,
            name=name,
            path=path,
            size=size,
            sha1=sha1,
            pick_code=pick_code,
            is_directory=is_directory,
            mtime=mtime,
        )


# 全局单例
_media_scanner: Optional[MediaScanner] = None


def get_media_scanner() -> MediaScanner:
    """获取全局媒体扫描器实例"""
    global _media_scanner
    if _media_scanner is None:
        _media_scanner = MediaScanner()
    return _media_scanner
