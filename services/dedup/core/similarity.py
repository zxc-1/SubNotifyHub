"""相似度匹配器

实现文件名相似度匹配功能：
- Levenshtein 距离计算
- 文件名标准化（去除分辨率、编码等标记）
- 相似文件查找和分组
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from ..models import MediaFile


@dataclass
class SimilarMatch:
    """相似匹配结果"""
    file: MediaFile
    similarity: float  # 0-1
    normalized_name: str


@dataclass
class SimilarGroup:
    """相似文件组"""
    group_id: str
    representative_name: str
    files: List[SimilarMatch] = field(default_factory=list)
    avg_similarity: float = 0.0


class SimilarityMatcher:
    """文件名相似度匹配器
    
    使用 Levenshtein 距离计算文件名相似度，
    支持配置相似度阈值和文件大小差异阈值。
    """
    
    # 需要去除的常见标记模式
    REMOVE_PATTERNS = [
        r'\[.*?\]',           # [xxx]
        r'\(.*?\)',           # (xxx)
        r'\{.*?\}',           # {xxx}
        r'2160p|1080p|720p|480p|4k|uhd',
        r'hevc|x265|h\.?265|avc|x264|h\.?264|av1|vp9',
        r'remux|bluray|blu-ray|web-dl|webrip|hdtv|dvdrip',
        r'dts|truehd|atmos|aac|ac3|eac3|flac|dts-hd\.?ma',
        r'hdr|hdr10\+?|dolby\s*vision|dv|hlg',
        r'10bit|8bit',
        r'proper|repack|internal',
        r'-[a-z0-9]+$',       # 发布组后缀
    ]
    
    def __init__(
        self,
        threshold: float = 0.8,
        size_diff_threshold: float = 0.5,
    ) -> None:
        """初始化相似度匹配器
        
        Args:
            threshold: 相似度阈值，0-1，默认 0.8
            size_diff_threshold: 文件大小差异阈值，0-1，默认 0.5 (50%)
        """
        if not 0 <= threshold <= 1:
            raise ValueError("threshold must be between 0 and 1")
        if not 0 <= size_diff_threshold <= 1:
            raise ValueError("size_diff_threshold must be between 0 and 1")
        
        self._threshold = threshold
        self._size_diff_threshold = size_diff_threshold
    
    @property
    def threshold(self) -> float:
        """获取相似度阈值"""
        return self._threshold
    
    @property
    def size_diff_threshold(self) -> float:
        """获取文件大小差异阈值"""
        return self._size_diff_threshold
    
    def calculate_similarity(self, name1: str, name2: str) -> float:
        """计算两个文件名的相似度
        
        使用 Levenshtein 距离计算相似度。
        
        Args:
            name1: 第一个文件名
            name2: 第二个文件名
            
        Returns:
            相似度值，0-1 之间
        """
        if not name1 or not name2:
            return 0.0
        
        # 标准化文件名
        norm1 = self._normalize_name(name1)
        norm2 = self._normalize_name(name2)
        
        if not norm1 or not norm2:
            return 0.0
        
        # 完全相同
        if norm1 == norm2:
            return 1.0
        
        # 计算 Levenshtein 距离
        distance = self._levenshtein_distance(norm1, norm2)
        max_len = max(len(norm1), len(norm2))
        
        # 转换为相似度
        similarity = 1.0 - (distance / max_len)
        return max(0.0, min(1.0, similarity))
    
    def find_similar(
        self,
        file: MediaFile,
        candidates: List[MediaFile],
    ) -> List[SimilarMatch]:
        """在候选列表中查找相似文件
        
        Args:
            file: 目标文件
            candidates: 候选文件列表
            
        Returns:
            相似匹配结果列表（按相似度降序）
        """
        if not file or not candidates:
            return []
        
        file_name = file.name or file.path.rsplit("/", 1)[-1] if file.path else ""
        if not file_name:
            return []
        
        matches: List[SimilarMatch] = []
        
        for candidate in candidates:
            # 跳过自身
            if candidate.file_id == file.file_id:
                continue
            
            cand_name = candidate.name or candidate.path.rsplit("/", 1)[-1] if candidate.path else ""
            if not cand_name:
                continue
            
            # 计算相似度
            similarity = self.calculate_similarity(file_name, cand_name)
            
            # 检查是否超过阈值
            if similarity >= self._threshold:
                # 检查文件大小差异
                if self._check_size_diff(file.size, candidate.size):
                    matches.append(SimilarMatch(
                        file=candidate,
                        similarity=similarity,
                        normalized_name=self._normalize_name(cand_name),
                    ))
        
        # 按相似度降序排序
        matches.sort(key=lambda m: m.similarity, reverse=True)
        return matches
    
    def group_by_similarity(
        self,
        files: List[MediaFile],
    ) -> List[SimilarGroup]:
        """按相似度分组
        
        使用贪婪算法将文件按相似度分组。
        
        Args:
            files: 文件列表
            
        Returns:
            相似文件组列表
        """
        if not files:
            return []
        
        groups: List[SimilarGroup] = []
        processed: set = set()
        
        for file in files:
            if file.file_id in processed:
                continue
            
            # 查找相似文件
            similar = self.find_similar(file, files)
            
            if similar:
                # 创建新组
                file_name = file.name or file.path.rsplit("/", 1)[-1] if file.path else ""
                normalized = self._normalize_name(file_name)
                
                group_files = [SimilarMatch(
                    file=file,
                    similarity=1.0,
                    normalized_name=normalized,
                )]
                
                for match in similar:
                    if match.file.file_id not in processed:
                        group_files.append(match)
                        processed.add(match.file.file_id)
                
                # 计算平均相似度
                avg_sim = sum(m.similarity for m in group_files) / len(group_files)
                
                groups.append(SimilarGroup(
                    group_id=str(uuid.uuid4()),
                    representative_name=normalized,
                    files=group_files,
                    avg_similarity=avg_sim,
                ))
                
                processed.add(file.file_id)
        
        return groups
    
    def _normalize_name(self, name: str) -> str:
        """标准化文件名
        
        去除分辨率、编码、来源等常见标记。
        
        Args:
            name: 原始文件名
            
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
        for pattern in self.REMOVE_PATTERNS:
            result = re.sub(pattern, '', result, flags=re.IGNORECASE)
        
        # 去除多余空格和特殊字符
        result = re.sub(r'[._\-\s]+', ' ', result)
        result = result.strip()
        
        return result
    
    def _levenshtein_distance(self, s1: str, s2: str) -> int:
        """计算 Levenshtein 距离
        
        使用动态规划算法计算两个字符串的编辑距离。
        
        Args:
            s1: 第一个字符串
            s2: 第二个字符串
            
        Returns:
            编辑距离
        """
        if len(s1) < len(s2):
            s1, s2 = s2, s1
        
        if len(s2) == 0:
            return len(s1)
        
        # 使用一维数组优化空间
        prev_row = list(range(len(s2) + 1))
        
        for i, c1 in enumerate(s1):
            curr_row = [i + 1]
            for j, c2 in enumerate(s2):
                # 插入、删除、替换
                insertions = prev_row[j + 1] + 1
                deletions = curr_row[j] + 1
                substitutions = prev_row[j] + (c1 != c2)
                curr_row.append(min(insertions, deletions, substitutions))
            prev_row = curr_row
        
        return prev_row[-1]
    
    def _check_size_diff(self, size1: int, size2: int) -> bool:
        """检查文件大小差异是否在阈值内
        
        Args:
            size1: 第一个文件大小
            size2: 第二个文件大小
            
        Returns:
            是否在阈值内
        """
        if size1 <= 0 or size2 <= 0:
            return True  # 无法比较时默认通过
        
        # 计算差异比例
        diff = abs(size1 - size2)
        max_size = max(size1, size2)
        diff_ratio = diff / max_size
        
        return diff_ratio <= self._size_diff_threshold


# 全局单例
_matcher: Optional[SimilarityMatcher] = None


def get_similarity_matcher(
    threshold: float = 0.8,
    size_diff_threshold: float = 0.5,
) -> SimilarityMatcher:
    """获取全局相似度匹配器实例
    
    Args:
        threshold: 相似度阈值
        size_diff_threshold: 文件大小差异阈值
        
    Returns:
        相似度匹配器实例
    """
    global _matcher
    if _matcher is None:
        _matcher = SimilarityMatcher(threshold, size_diff_threshold)
    return _matcher
