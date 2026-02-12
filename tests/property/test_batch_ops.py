"""批量操作服务属性测试

Property 49: 批量选择正确性
Validates: Requirements 21.1, 21.4
"""

from __future__ import annotations

import asyncio
from typing import List

import pytest
from hypothesis import given, strategies as st, settings

from services.dedup.models import MediaFile, DuplicateGroup
from services.dedup.services.batch_ops import (
    BatchOpsService,
    BatchSelectCriteria,
    BatchSelectResult,
    get_batch_ops_service,
    reset_batch_ops_service,
)


def run_async(coro):
    """运行异步函数的辅助方法"""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# 策略：生成有效的分辨率
resolution_strategy = st.sampled_from(["4K", "1080p", "720p", "480p", "其他"])

# 策略：生成有效的编码
codec_strategy = st.sampled_from(["HEVC", "AVC", "VP9", "其他"])

# 策略：生成有效的来源
source_strategy = st.sampled_from(["REMUX", "BluRay", "WEB-DL", "HDTV", "其他"])

# 策略：生成有效的字幕类型
subtitle_strategy = st.sampled_from(["中字", "无字", "其他"])

# 策略：生成有效的马赛克状态
mosaic_strategy = st.sampled_from(["无码", "有码", "其他"])


# 策略：生成 MediaFile
@st.composite
def media_file_strategy(draw, is_adult: bool = False, is_recommended: bool = False):
    file_id = draw(st.text(min_size=8, max_size=16, alphabet="abcdef0123456789"))
    name = draw(st.text(min_size=5, max_size=50, alphabet="abcdefghijklmnopqrstuvwxyz0123456789._-"))
    path = "/" + draw(st.text(min_size=3, max_size=20, alphabet="abcdefghijklmnopqrstuvwxyz")) + "/" + name
    size = draw(st.integers(min_value=1024, max_value=50 * 1024 * 1024 * 1024))
    resolution = draw(resolution_strategy)
    codec = draw(codec_strategy)
    source = draw(source_strategy)
    quality_score = draw(st.floats(min_value=0, max_value=100, allow_nan=False, allow_infinity=False))
    
    file = MediaFile(
        file_id=file_id,
        name=name,
        path=path,
        size=size,
        sha1=draw(st.text(min_size=40, max_size=40, alphabet="abcdef0123456789")),
        pick_code=draw(st.text(min_size=10, max_size=20, alphabet="abcdefghijklmnopqrstuvwxyz0123456789")),
        resolution=resolution,
        codec=codec,
        source=source,
        quality_score=quality_score,
        is_recommended=is_recommended,
        is_adult=is_adult,
        data_source="115",
    )
    
    if is_adult:
        file.subtitle_type = draw(subtitle_strategy)
        file.mosaic_status = draw(mosaic_strategy)
    
    return file


# 策略：生成 DuplicateGroup
@st.composite
def duplicate_group_strategy(draw, min_files: int = 2, max_files: int = 5):
    group_id = draw(st.text(min_size=8, max_size=16, alphabet="abcdef0123456789"))
    media_title = draw(st.text(min_size=3, max_size=30, alphabet="abcdefghijklmnopqrstuvwxyz0123456789 "))
    is_adult = draw(st.booleans())
    
    # 生成文件列表，第一个是推荐版本
    num_files = draw(st.integers(min_value=min_files, max_value=max_files))
    files = []
    
    for i in range(num_files):
        file = draw(media_file_strategy(is_adult=is_adult, is_recommended=(i == 0)))
        files.append(file)
    
    # 计算统计信息
    total_size = sum(f.size for f in files)
    recommended_size = files[0].size if files else 0
    reclaimable_size = total_size - recommended_size
    
    return DuplicateGroup(
        group_id=group_id,
        media_title=media_title,
        media_id=draw(st.text(min_size=5, max_size=10, alphabet="0123456789")),
        media_type="adult" if is_adult else "movie",
        match_type=draw(st.sampled_from(["sha1", "tmdb", "av_id", "similar"])),
        file_count=len(files),
        total_size=total_size,
        reclaimable_size=reclaimable_size,
        recommended_file_id=files[0].file_id if files else None,
        best_score=max(f.quality_score for f in files) if files else 0,
        worst_score=min(f.quality_score for f in files) if files else 0,
        is_exact_duplicate=draw(st.booleans()),
        files=files,
    )


class TestBatchSelectCorrectness:
    """Property 49: 批量选择正确性
    
    **Validates: Requirements 21.1, 21.4**
    """
    
    def setup_method(self):
        reset_batch_ops_service()
        self.service = get_batch_ops_service()
    
    @given(st.lists(duplicate_group_strategy(), min_size=1, max_size=5))
    @settings(max_examples=50, deadline=None)
    def test_select_non_recommended_excludes_recommended(self, groups: List[DuplicateGroup]):
        """选择非推荐版本时，不应包含推荐版本"""
        result = self.service.select_all_non_recommended(groups)
        
        # 验证所有选中的文件都不是推荐版本
        for file in result.selected_files:
            assert not file.is_recommended, f"选中了推荐版本: {file.file_id}"
    
    @given(st.lists(duplicate_group_strategy(), min_size=1, max_size=5))
    @settings(max_examples=50, deadline=None)
    def test_select_non_recommended_count_matches(self, groups: List[DuplicateGroup]):
        """选择非推荐版本的数量应该正确"""
        result = self.service.select_all_non_recommended(groups)
        
        # 计算预期的非推荐文件数量
        expected_count = sum(
            len([f for f in g.files if not f.is_recommended])
            for g in groups
        )
        
        assert result.total_count == expected_count
        assert len(result.selected_files) == expected_count
    
    @given(
        st.lists(duplicate_group_strategy(), min_size=1, max_size=5),
        st.lists(resolution_strategy, min_size=1, max_size=3, unique=True),
    )
    @settings(max_examples=50, deadline=None)
    def test_select_by_resolution_filters_correctly(
        self,
        groups: List[DuplicateGroup],
        resolutions: List[str],
    ):
        """按分辨率选择时，只应包含指定分辨率的文件"""
        result = self.service.select_by_resolution(groups, resolutions, exclude=False)
        
        # 验证所有选中的文件都是指定分辨率
        for file in result.selected_files:
            assert file.resolution in resolutions, f"选中了非指定分辨率: {file.resolution}"
            assert not file.is_recommended, "选中了推荐版本"
    
    @given(
        st.lists(duplicate_group_strategy(), min_size=1, max_size=5),
        st.lists(resolution_strategy, min_size=1, max_size=2, unique=True),
    )
    @settings(max_examples=50, deadline=None)
    def test_select_exclude_resolution_filters_correctly(
        self,
        groups: List[DuplicateGroup],
        resolutions: List[str],
    ):
        """排除分辨率选择时，不应包含指定分辨率的文件"""
        result = self.service.select_by_resolution(groups, resolutions, exclude=True)
        
        # 验证所有选中的文件都不是指定分辨率
        for file in result.selected_files:
            assert file.resolution not in resolutions, f"选中了排除的分辨率: {file.resolution}"
            assert not file.is_recommended, "选中了推荐版本"
    
    @given(st.lists(duplicate_group_strategy(), min_size=1, max_size=5))
    @settings(max_examples=50, deadline=None)
    def test_select_total_size_is_sum_of_file_sizes(self, groups: List[DuplicateGroup]):
        """选择结果的总大小应该等于所有选中文件大小之和"""
        result = self.service.select_all_non_recommended(groups)
        
        expected_size = sum(f.size for f in result.selected_files)
        assert result.total_size == expected_size
    
    @given(st.lists(duplicate_group_strategy(), min_size=1, max_size=5))
    @settings(max_examples=50, deadline=None)
    def test_select_by_group_contains_all_selected_files(self, groups: List[DuplicateGroup]):
        """by_group 字典应该包含所有选中文件的 ID"""
        result = self.service.select_all_non_recommended(groups)
        
        # 收集 by_group 中的所有文件 ID
        all_ids_in_by_group = set()
        for file_ids in result.by_group.values():
            all_ids_in_by_group.update(file_ids)
        
        # 收集选中文件的所有 ID
        selected_ids = {f.file_id for f in result.selected_files}
        
        assert all_ids_in_by_group == selected_ids
    
    @given(
        st.lists(duplicate_group_strategy(), min_size=1, max_size=5),
        st.floats(min_value=0, max_value=50, allow_nan=False, allow_infinity=False),
        st.floats(min_value=50, max_value=100, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=50, deadline=None)
    def test_select_by_score_range_filters_correctly(
        self,
        groups: List[DuplicateGroup],
        min_score: float,
        max_score: float,
    ):
        """按评分范围选择时，只应包含指定范围内的文件"""
        criteria = BatchSelectCriteria(
            min_score=min_score,
            max_score=max_score,
            select_non_recommended=True,
        )
        result = self.service.select_files(groups, criteria)
        
        # 验证所有选中的文件评分都在范围内
        for file in result.selected_files:
            assert min_score <= file.quality_score <= max_score, \
                f"选中了范围外的评分: {file.quality_score}"
            assert not file.is_recommended, "选中了推荐版本"
    
    @given(
        st.lists(duplicate_group_strategy(), min_size=1, max_size=5),
        st.text(min_size=1, max_size=5, alphabet="abcdefghijklmnopqrstuvwxyz"),
    )
    @settings(max_examples=50, deadline=None)
    def test_select_by_path_contains_filters_correctly(
        self,
        groups: List[DuplicateGroup],
        path_keyword: str,
    ):
        """按路径关键字选择时，只应包含路径包含关键字的文件"""
        criteria = BatchSelectCriteria(
            path_contains=path_keyword,
            select_non_recommended=True,
        )
        result = self.service.select_files(groups, criteria)
        
        # 验证所有选中的文件路径都包含关键字
        for file in result.selected_files:
            assert path_keyword.lower() in file.path.lower(), \
                f"选中了不包含关键字的路径: {file.path}"
    
    @given(st.lists(duplicate_group_strategy(), min_size=0, max_size=5))
    @settings(max_examples=50, deadline=None)
    def test_empty_groups_returns_empty_result(self, groups: List[DuplicateGroup]):
        """空组列表应该返回空结果"""
        if not groups:
            result = self.service.select_all_non_recommended(groups)
            assert result.total_count == 0
            assert len(result.selected_files) == 0
            assert result.total_size == 0
            assert len(result.by_group) == 0


class TestBatchSelectAdultContent:
    """成人内容批量选择测试"""
    
    def setup_method(self):
        reset_batch_ops_service()
        self.service = get_batch_ops_service()
    
    @given(
        st.lists(duplicate_group_strategy(), min_size=1, max_size=5),
        st.lists(subtitle_strategy, min_size=1, max_size=2, unique=True),
    )
    @settings(max_examples=50, deadline=None)
    def test_select_by_subtitle_filters_adult_only(
        self,
        groups: List[DuplicateGroup],
        subtitle_types: List[str],
    ):
        """按字幕类型选择时，只处理成人内容"""
        result = self.service.select_by_subtitle(groups, subtitle_types, exclude=False)
        
        # 验证所有选中的文件都是成人内容且字幕类型匹配
        for file in result.selected_files:
            assert file.is_adult, "选中了非成人内容"
            if hasattr(file, 'subtitle_type') and file.subtitle_type:
                assert file.subtitle_type in subtitle_types, \
                    f"选中了非指定字幕类型: {file.subtitle_type}"
    
    @given(
        st.lists(duplicate_group_strategy(), min_size=1, max_size=5),
        st.lists(mosaic_strategy, min_size=1, max_size=2, unique=True),
    )
    @settings(max_examples=50, deadline=None)
    def test_select_by_mosaic_filters_adult_only(
        self,
        groups: List[DuplicateGroup],
        mosaic_status: List[str],
    ):
        """按马赛克状态选择时，只处理成人内容"""
        result = self.service.select_by_mosaic(groups, mosaic_status, exclude=False)
        
        # 验证所有选中的文件都是成人内容且马赛克状态匹配
        for file in result.selected_files:
            assert file.is_adult, "选中了非成人内容"
            if hasattr(file, 'mosaic_status') and file.mosaic_status:
                assert file.mosaic_status in mosaic_status, \
                    f"选中了非指定马赛克状态: {file.mosaic_status}"
