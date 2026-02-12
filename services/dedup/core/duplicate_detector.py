"""重复检测器

实现多策略重复文件检测：
1. SHA1 精确匹配（最高优先级，内容完全相同）
2. TMDB ID / 番号匹配（同一媒体不同版本）
3. 文件名相似度匹配（疑似重复）
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from core.media_identity import extract_code, is_av_style

from ..models import (
    DuplicateGroup,
    MediaFile,
    DetectorConfig,
)
from .quality_scorer import QualityScorer


@dataclass
class DetectionResult:
    """检测结果"""
    groups: List[DuplicateGroup] = field(default_factory=list)
    total_files: int = 0
    duplicate_files: int = 0
    reclaimable_size: int = 0


class DuplicateDetector:
    """重复检测器
    
    支持多种匹配策略：
    - SHA1 精确匹配：内容完全相同的文件
    - 媒体 ID 匹配：TMDB ID 或番号相同的文件
    - 相似度匹配：文件名相似的文件（可选）
    """
    
    def __init__(
        self,
        config: Optional[DetectorConfig] = None,
        quality_scorer: Optional[QualityScorer] = None,
    ) -> None:
        self._config = config or DetectorConfig()
        self._quality_scorer = quality_scorer or QualityScorer()
    
    def detect(self, files: List[MediaFile]) -> DetectionResult:
        """检测重复文件
        
        Args:
            files: 媒体文件列表
            
        Returns:
            检测结果
        """
        if not files:
            return DetectionResult()
        
        groups: List[DuplicateGroup] = []
        processed_ids: Set[str] = set()
        
        # 第一轮：SHA1 精确匹配
        sha1_groups, remaining = self._group_by_sha1(files)
        for group in sha1_groups:
            groups.append(group)
            for f in group.files:
                processed_ids.add(f.file_id)
        
        # 第二轮：媒体 ID 匹配（TMDB ID / 番号）
        media_id_groups, remaining = self._group_by_media_id(remaining)
        for group in media_id_groups:
            groups.append(group)
            for f in group.files:
                processed_ids.add(f.file_id)
        
        # 第三轮：相似度匹配（可选）
        if self._config.enable_similarity_match:
            similarity_groups, _ = self._group_by_similarity(remaining)
            for group in similarity_groups:
                groups.append(group)
                for f in group.files:
                    processed_ids.add(f.file_id)
        
        # 计算统计信息
        total_files = len(files)
        duplicate_files = sum(g.file_count for g in groups)
        reclaimable_size = sum(g.reclaimable_size for g in groups)
        
        return DetectionResult(
            groups=groups,
            total_files=total_files,
            duplicate_files=duplicate_files,
            reclaimable_size=reclaimable_size,
        )
    
    def _group_by_sha1(
        self,
        files: List[MediaFile],
    ) -> Tuple[List[DuplicateGroup], List[MediaFile]]:
        """按 SHA1 分组
        
        Args:
            files: 文件列表
            
        Returns:
            (重复组列表, 剩余文件列表)
        """
        sha1_map: Dict[str, List[MediaFile]] = {}
        no_sha1: List[MediaFile] = []
        
        for f in files:
            if f.sha1:
                sha1_map.setdefault(f.sha1, []).append(f)
            else:
                no_sha1.append(f)
        
        groups: List[DuplicateGroup] = []
        remaining: List[MediaFile] = list(no_sha1)
        
        for sha1, group_files in sha1_map.items():
            if len(group_files) >= 2:
                group = self._create_group(
                    group_files,
                    match_type="sha1",
                    is_exact_duplicate=True,
                )
                groups.append(group)
            else:
                remaining.extend(group_files)
        
        return groups, remaining
    
    def _group_by_media_id(
        self,
        files: List[MediaFile],
    ) -> Tuple[List[DuplicateGroup], List[MediaFile]]:
        """按媒体 ID 分组（TMDB ID / 番号）
        
        Args:
            files: 文件列表
            
        Returns:
            (重复组列表, 剩余文件列表)
        """
        media_id_map: Dict[str, List[MediaFile]] = {}
        no_media_id: List[MediaFile] = []
        
        for f in files:
            media_id = f.media_id or self._extract_media_id(f.path)
            if media_id:
                media_id_map.setdefault(media_id, []).append(f)
            else:
                no_media_id.append(f)
        
        groups: List[DuplicateGroup] = []
        remaining: List[MediaFile] = list(no_media_id)
        
        for media_id, group_files in media_id_map.items():
            if len(group_files) >= 2:
                group = self._create_group(
                    group_files,
                    match_type="media_id",
                    is_exact_duplicate=False,
                )
                groups.append(group)
            else:
                remaining.extend(group_files)
        
        return groups, remaining
    
    def _group_by_similarity(
        self,
        files: List[MediaFile],
    ) -> Tuple[List[DuplicateGroup], List[MediaFile]]:
        """按文件名相似度分组
        
        Args:
            files: 文件列表
            
        Returns:
            (重复组列表, 剩余文件列表)
        """
        # 简化实现：按标准化文件名分组
        name_map: Dict[str, List[MediaFile]] = {}
        
        for f in files:
            normalized = self._normalize_filename(f.name or f.path)
            name_map.setdefault(normalized, []).append(f)
        
        groups: List[DuplicateGroup] = []
        remaining: List[MediaFile] = []
        
        for name, group_files in name_map.items():
            if len(group_files) >= 2:
                group = self._create_group(
                    group_files,
                    match_type="similarity",
                    is_exact_duplicate=False,
                )
                groups.append(group)
            else:
                remaining.extend(group_files)
        
        return groups, remaining
    
    def _extract_media_id(self, path: str) -> Optional[str]:
        """从路径提取媒体 ID
        
        Args:
            path: 文件路径
            
        Returns:
            媒体 ID
        """
        if not path:
            return None
        
        # 尝试提取番号
        code = extract_code(path)
        if code:
            return f"code:{code}"
        
        # 尝试提取 TMDB ID
        tmdb_match = re.search(r'\{?tmdb[_-]?(\d+)\}?', path, re.IGNORECASE)
        if tmdb_match:
            return f"tmdb:{tmdb_match.group(1)}"
        
        # 尝试提取 IMDB ID
        imdb_match = re.search(r'\{?imdb[_-]?(tt\d+)\}?', path, re.IGNORECASE)
        if imdb_match:
            return f"imdb:{imdb_match.group(1)}"
        
        return None
    
    def _normalize_filename(self, name: str) -> str:
        """标准化文件名用于相似度比较
        
        Args:
            name: 文件名
            
        Returns:
            标准化后的文件名
        """
        if not name:
            return ""
        
        # 转小写
        result = name.lower()
        
        # 去除扩展名
        if "." in result:
            result = result.rsplit(".", 1)[0]
        
        # 去除常见标记
        patterns = [
            r'\[.*?\]',      # [xxx]
            r'\(.*?\)',      # (xxx)
            r'\{.*?\}',      # {xxx}
            r'2160p|1080p|720p|480p',
            r'4k|uhd',
            r'hevc|x265|h\.?265',
            r'avc|x264|h\.?264',
            r'remux|bluray|blu-ray|web-dl|webrip|hdtv',
            r'dts|truehd|atmos|aac|ac3',
            r'hdr|hdr10|dolby\s*vision|dv',
        ]
        for pattern in patterns:
            result = re.sub(pattern, '', result, flags=re.IGNORECASE)
        
        # 去除多余空格和特殊字符
        result = re.sub(r'[._\-\s]+', ' ', result)
        result = result.strip()
        
        return result
    
    def _create_group(
        self,
        files: List[MediaFile],
        match_type: str,
        is_exact_duplicate: bool,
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
        scored_files: List[MediaFile] = []
        for f in files:
            is_adult = f.is_adult or is_av_style(f.path, f.name)
            f.is_adult = is_adult
            score, _ = self._quality_scorer.score(f)
            f.quality_score = score
            scored_files.append(f)
        
        # 推荐保留版本
        group = DuplicateGroup(
            group_id=str(uuid.uuid4()),
            media_title="",
            media_id="",
            media_type="movie",
            files=scored_files,
        )
        recommended = self._quality_scorer.recommend_keep(group)
        for f in scored_files:
            f.is_recommended = (f.file_id == recommended.file_id)
        
        # 计算统计信息
        total_size = sum(f.size for f in scored_files)
        reclaimable_size = total_size - recommended.size
        
        # 提取媒体信息
        media_title = self._extract_title(scored_files)
        media_id = scored_files[0].media_id or self._extract_media_id(scored_files[0].path) or ""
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
    
    def _extract_title(self, files: List[MediaFile]) -> str:
        """从文件列表提取媒体标题
        
        Args:
            files: 文件列表
            
        Returns:
            媒体标题
        """
        if not files:
            return "未知"
        
        name = files[0].name or ""
        if not name and files[0].path:
            name = files[0].path.rsplit("/", 1)[-1]
        
        # 去除扩展名
        if "." in name:
            name = name.rsplit(".", 1)[0]
        
        # 去除常见标记
        patterns = [
            r'\[.*?\]',
            r'\(.*?\)',
            r'\{.*?\}',
        ]
        for pattern in patterns:
            name = re.sub(pattern, '', name)
        
        return name.strip() or "未知"


# 全局单例
_detector: Optional[DuplicateDetector] = None


def get_duplicate_detector() -> DuplicateDetector:
    """获取全局重复检测器实例"""
    global _detector
    if _detector is None:
        _detector = DuplicateDetector()
    return _detector
