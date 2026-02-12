"""批量操作服务

实现批量选择和批量清理功能。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from ..models import MediaFile, DuplicateGroup, CleanRequest, CleanResult


@dataclass
class BatchSelectCriteria:
    """批量选择条件"""
    
    # 分辨率筛选
    resolutions: List[str] = field(default_factory=list)  # ["4K", "1080p", "720p"]
    exclude_resolutions: List[str] = field(default_factory=list)
    
    # 编码筛选
    codecs: List[str] = field(default_factory=list)  # ["HEVC", "AVC"]
    exclude_codecs: List[str] = field(default_factory=list)
    
    # 来源筛选
    sources: List[str] = field(default_factory=list)  # ["REMUX", "BluRay", "WEB-DL"]
    exclude_sources: List[str] = field(default_factory=list)
    
    # 成人内容筛选
    subtitle_types: List[str] = field(default_factory=list)  # ["中字", "无字"]
    mosaic_status: List[str] = field(default_factory=list)  # ["无码", "有码"]
    
    # 评分筛选
    min_score: Optional[float] = None
    max_score: Optional[float] = None
    
    # 大小筛选
    min_size: Optional[int] = None  # bytes
    max_size: Optional[int] = None
    
    # 路径筛选
    path_contains: Optional[str] = None
    path_not_contains: Optional[str] = None
    
    # 特殊选项
    select_non_recommended: bool = False  # 选择所有非推荐版本
    select_duplicates_only: bool = False  # 仅选择重复文件（排除推荐）


@dataclass
class BatchSelectResult:
    """批量选择结果"""
    
    selected_files: List[MediaFile]
    total_count: int
    total_size: int
    by_group: Dict[str, List[str]]  # group_id -> [file_id, ...]


@dataclass
class BatchCleanRequest:
    """批量清理请求"""
    
    file_ids: List[str]
    action: str = "move"  # move, trash, delete
    target_dir: Optional[str] = None
    dry_run: bool = False


@dataclass
class BatchCleanResult:
    """批量清理结果"""
    
    success_count: int
    failed_count: int
    released_size: int
    failed_files: List[Dict[str, Any]]
    dry_run: bool


class BatchOpsService:
    """批量操作服务"""
    
    def __init__(self):
        self._cleaner = None
    
    @property
    def cleaner(self):
        if self._cleaner is None:
            from .cleaner import get_cleaner
            self._cleaner = get_cleaner()
        return self._cleaner
    
    def select_files(
        self,
        groups: List[DuplicateGroup],
        criteria: BatchSelectCriteria,
    ) -> BatchSelectResult:
        """根据条件批量选择文件
        
        Args:
            groups: 重复组列表
            criteria: 选择条件
            
        Returns:
            BatchSelectResult: 选择结果
        """
        selected_files: List[MediaFile] = []
        by_group: Dict[str, List[str]] = {}
        
        for group in groups:
            group_selected: List[str] = []
            
            for file in group.files:
                if self._match_criteria(file, criteria):
                    selected_files.append(file)
                    group_selected.append(file.file_id)
            
            if group_selected:
                by_group[group.group_id] = group_selected
        
        total_size = sum(f.size for f in selected_files)
        
        return BatchSelectResult(
            selected_files=selected_files,
            total_count=len(selected_files),
            total_size=total_size,
            by_group=by_group,
        )
    
    def _match_criteria(self, file: MediaFile, criteria: BatchSelectCriteria) -> bool:
        """检查文件是否匹配选择条件"""
        
        # 特殊选项：选择非推荐版本
        if criteria.select_non_recommended:
            if file.is_recommended:
                return False
        
        # 特殊选项：仅选择重复文件
        if criteria.select_duplicates_only:
            if file.is_recommended:
                return False
        
        # 分辨率筛选
        if criteria.resolutions:
            if file.resolution not in criteria.resolutions:
                return False
        if criteria.exclude_resolutions:
            if file.resolution in criteria.exclude_resolutions:
                return False
        
        # 编码筛选
        if criteria.codecs:
            if file.codec not in criteria.codecs:
                return False
        if criteria.exclude_codecs:
            if file.codec in criteria.exclude_codecs:
                return False
        
        # 来源筛选
        if criteria.sources:
            if file.source not in criteria.sources:
                return False
        if criteria.exclude_sources:
            if file.source in criteria.exclude_sources:
                return False
        
        # 成人内容筛选
        if file.is_adult:
            if criteria.subtitle_types:
                if file.subtitle_type not in criteria.subtitle_types:
                    return False
            if criteria.mosaic_status:
                if file.mosaic_status not in criteria.mosaic_status:
                    return False
        
        # 评分筛选
        if criteria.min_score is not None:
            if file.quality_score < criteria.min_score:
                return False
        if criteria.max_score is not None:
            if file.quality_score > criteria.max_score:
                return False
        
        # 大小筛选
        if criteria.min_size is not None:
            if file.size < criteria.min_size:
                return False
        if criteria.max_size is not None:
            if file.size > criteria.max_size:
                return False
        
        # 路径筛选
        if criteria.path_contains:
            if criteria.path_contains.lower() not in file.path.lower():
                return False
        if criteria.path_not_contains:
            if criteria.path_not_contains.lower() in file.path.lower():
                return False
        
        return True
    
    def select_all_non_recommended(
        self,
        groups: List[DuplicateGroup],
    ) -> BatchSelectResult:
        """选择所有非推荐版本
        
        Args:
            groups: 重复组列表
            
        Returns:
            BatchSelectResult: 选择结果
        """
        criteria = BatchSelectCriteria(select_non_recommended=True)
        return self.select_files(groups, criteria)
    
    def select_by_resolution(
        self,
        groups: List[DuplicateGroup],
        resolutions: List[str],
        exclude: bool = False,
    ) -> BatchSelectResult:
        """按分辨率选择文件
        
        Args:
            groups: 重复组列表
            resolutions: 分辨率列表
            exclude: 是否排除这些分辨率
            
        Returns:
            BatchSelectResult: 选择结果
        """
        if exclude:
            criteria = BatchSelectCriteria(
                exclude_resolutions=resolutions,
                select_non_recommended=True,
            )
        else:
            criteria = BatchSelectCriteria(
                resolutions=resolutions,
                select_non_recommended=True,
            )
        return self.select_files(groups, criteria)
    
    def select_by_subtitle(
        self,
        groups: List[DuplicateGroup],
        subtitle_types: List[str],
        exclude: bool = False,
    ) -> BatchSelectResult:
        """按字幕类型选择文件（成人内容）
        
        Args:
            groups: 重复组列表
            subtitle_types: 字幕类型列表
            exclude: 是否排除这些类型
            
        Returns:
            BatchSelectResult: 选择结果
        """
        # 只处理成人内容组
        adult_groups = [g for g in groups if g.media_type == "adult"]
        
        if exclude:
            # 排除指定字幕类型 = 选择其他字幕类型
            all_types = {"中字", "无字", "其他"}
            include_types = list(all_types - set(subtitle_types))
            criteria = BatchSelectCriteria(
                subtitle_types=include_types,
                select_non_recommended=True,
            )
        else:
            criteria = BatchSelectCriteria(
                subtitle_types=subtitle_types,
                select_non_recommended=True,
            )
        return self.select_files(adult_groups, criteria)
    
    def select_by_mosaic(
        self,
        groups: List[DuplicateGroup],
        mosaic_status: List[str],
        exclude: bool = False,
    ) -> BatchSelectResult:
        """按马赛克状态选择文件（成人内容）
        
        Args:
            groups: 重复组列表
            mosaic_status: 马赛克状态列表
            exclude: 是否排除这些状态
            
        Returns:
            BatchSelectResult: 选择结果
        """
        # 只处理成人内容组
        adult_groups = [g for g in groups if g.media_type == "adult"]
        
        if exclude:
            all_status = {"无码", "有码", "其他"}
            include_status = list(all_status - set(mosaic_status))
            criteria = BatchSelectCriteria(
                mosaic_status=include_status,
                select_non_recommended=True,
            )
        else:
            criteria = BatchSelectCriteria(
                mosaic_status=mosaic_status,
                select_non_recommended=True,
            )
        return self.select_files(adult_groups, criteria)
    
    async def batch_clean(
        self,
        request: BatchCleanRequest,
    ) -> BatchCleanResult:
        """批量清理文件
        
        Args:
            request: 批量清理请求
            
        Returns:
            BatchCleanResult: 清理结果
        """
        clean_request = CleanRequest(
            file_ids=request.file_ids,
            action=request.action,
            target_dir=request.target_dir,
        )
        
        if request.dry_run:
            result = await self.cleaner.preview_clean(clean_request)
        else:
            result = await self.cleaner.clean_files(clean_request)
        
        return BatchCleanResult(
            success_count=result.success_count,
            failed_count=result.failed_count,
            released_size=result.released_size,
            failed_files=result.failed_files,
            dry_run=request.dry_run,
        )
    
    async def clean_all_non_recommended(
        self,
        groups: List[DuplicateGroup],
        action: str = "move",
        target_dir: Optional[str] = None,
        dry_run: bool = False,
    ) -> BatchCleanResult:
        """清理所有非推荐版本
        
        Args:
            groups: 重复组列表
            action: 清理方式
            target_dir: 目标目录
            dry_run: 是否模拟运行
            
        Returns:
            BatchCleanResult: 清理结果
        """
        selection = self.select_all_non_recommended(groups)
        
        if not selection.selected_files:
            return BatchCleanResult(
                success_count=0,
                failed_count=0,
                released_size=0,
                failed_files=[],
                dry_run=dry_run,
            )
        
        file_ids = [f.file_id for f in selection.selected_files]
        request = BatchCleanRequest(
            file_ids=file_ids,
            action=action,
            target_dir=target_dir,
            dry_run=dry_run,
        )
        
        return await self.batch_clean(request)


# 单例
_batch_ops_service: Optional[BatchOpsService] = None


def get_batch_ops_service() -> BatchOpsService:
    """获取批量操作服务单例"""
    global _batch_ops_service
    if _batch_ops_service is None:
        _batch_ops_service = BatchOpsService()
    return _batch_ops_service


def reset_batch_ops_service() -> None:
    """重置批量操作服务（用于测试）"""
    global _batch_ops_service
    _batch_ops_service = None
