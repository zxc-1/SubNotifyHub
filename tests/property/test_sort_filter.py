"""排序筛选属性测试

Property 50: 排序结果正确性
Property 51: 筛选结果正确性

Validates: Requirements 22.1, 22.2, 22.3, 22.4, 22.5, 22.6
"""

from __future__ import annotations

import asyncio
from typing import List, Optional

import pytest
from hypothesis import given, settings, strategies as st

from services.dedup.models import DuplicateGroup, MediaFile


# =============================================================================
# Test Helpers
# =============================================================================

def run_async(coro):
    """运行异步函数的辅助方法"""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def create_test_file(
    file_id: str,
    path: str,
    size: int = 1000,
    quality_score: float = 50.0,
) -> MediaFile:
    """创建测试用媒体文件"""
    return MediaFile(
        file_id=file_id,
        path=path,
        name=path.split("/")[-1] if "/" in path else path,
        size=size,
        sha1=f"sha1_{file_id}",
        pick_code=f"pick_{file_id}",
        quality_score=quality_score,
        is_recommended=False,
        is_adult=False,
        data_source="115",
    )


def create_test_group(
    group_id: str,
    media_type: str = "movie",
    match_type: str = "exact",
    file_count: int = 2,
    total_size: int = 2000,
    reclaimable_size: int = 1000,
    best_score: float = 80.0,
    worst_score: float = 40.0,
    files: Optional[List[MediaFile]] = None,
) -> DuplicateGroup:
    """创建测试用重复组"""
    if files is None:
        files = [
            create_test_file(f"{group_id}_f1", f"/path/{group_id}/file1.mkv", 1000, best_score),
            create_test_file(f"{group_id}_f2", f"/path/{group_id}/file2.mkv", 1000, worst_score),
        ]
    
    return DuplicateGroup(
        group_id=group_id,
        media_title=f"Test Media {group_id}",
        media_id=f"tmdb:{group_id}",
        media_type=media_type,
        match_type=match_type,
        file_count=file_count,
        total_size=total_size,
        reclaimable_size=reclaimable_size,
        files=files,
        recommended_file_id=files[0].file_id if files else None,
        best_score=best_score,
        worst_score=worst_score,
        is_exact_duplicate=(match_type == "exact"),
    )


# =============================================================================
# Sorting Functions (mirrors API logic)
# =============================================================================

def sort_groups(
    groups: List[DuplicateGroup],
    sort_by: str,
    sort_order: str = "desc",
) -> List[DuplicateGroup]:
    """对重复组列表进行排序"""
    reverse = sort_order == "desc"
    
    if sort_by == "reclaimable_size":
        return sorted(groups, key=lambda g: g.reclaimable_size, reverse=reverse)
    elif sort_by == "file_count":
        return sorted(groups, key=lambda g: g.file_count, reverse=reverse)
    elif sort_by == "score_diff":
        return sorted(
            groups,
            key=lambda g: (g.best_score or 0) - (g.worst_score or 0),
            reverse=reverse,
        )
    elif sort_by == "total_size":
        return sorted(groups, key=lambda g: g.total_size, reverse=reverse)
    else:
        return groups


def filter_groups(
    groups: List[DuplicateGroup],
    media_type: Optional[str] = None,
    match_type: Optional[str] = None,
    path_filter: Optional[str] = None,
) -> List[DuplicateGroup]:
    """对重复组列表进行筛选"""
    result = groups
    
    if media_type:
        result = [g for g in result if g.media_type == media_type]
    
    if match_type:
        result = [g for g in result if g.match_type == match_type]
    
    if path_filter:
        path_filter_lower = path_filter.lower()
        result = [
            g for g in result
            if any(path_filter_lower in f.path.lower() for f in g.files)
        ]
    
    return result


# =============================================================================
# Strategies
# =============================================================================

media_types = st.sampled_from(["movie", "series", "adult"])
match_types = st.sampled_from(["exact", "media_id", "similarity"])
sort_fields = st.sampled_from(["reclaimable_size", "file_count", "score_diff", "total_size"])
sort_orders = st.sampled_from(["asc", "desc"])


@st.composite
def duplicate_group_strategy(draw):
    """生成随机重复组"""
    group_id = draw(st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=4, max_size=8))
    media_type = draw(media_types)
    match_type = draw(match_types)
    file_count = draw(st.integers(min_value=2, max_value=10))
    total_size = draw(st.integers(min_value=1000, max_value=100000000))
    reclaimable_size = draw(st.integers(min_value=0, max_value=total_size))
    best_score = draw(st.floats(min_value=0.0, max_value=100.0, allow_nan=False))
    worst_score = draw(st.floats(min_value=0.0, max_value=best_score, allow_nan=False))
    
    # 生成文件列表
    files = []
    for i in range(file_count):
        path_parts = draw(st.lists(
            st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_", min_size=1, max_size=10),
            min_size=1,
            max_size=4,
        ))
        path = "/" + "/".join(path_parts) + f"/file{i}.mkv"
        score = draw(st.floats(min_value=worst_score, max_value=best_score, allow_nan=False))
        files.append(create_test_file(f"{group_id}_f{i}", path, total_size // file_count, score))
    
    return create_test_group(
        group_id=group_id,
        media_type=media_type,
        match_type=match_type,
        file_count=file_count,
        total_size=total_size,
        reclaimable_size=reclaimable_size,
        best_score=best_score,
        worst_score=worst_score,
        files=files,
    )


@st.composite
def groups_list_strategy(draw, min_size=0, max_size=20):
    """生成重复组列表"""
    count = draw(st.integers(min_value=min_size, max_value=max_size))
    groups = []
    for i in range(count):
        group = draw(duplicate_group_strategy())
        # 确保 group_id 唯一
        group.group_id = f"group_{i}_{group.group_id}"
        groups.append(group)
    return groups


# =============================================================================
# Property 50: 排序结果正确性
# =============================================================================

class TestSortingCorrectness:
    """Property 50: 排序结果正确性
    
    Validates: Requirements 22.1, 22.2, 22.3
    """

    @given(groups=groups_list_strategy(min_size=0, max_size=20), sort_order=sort_orders)
    @settings(max_examples=100)
    def test_sort_by_reclaimable_size(self, groups: List[DuplicateGroup], sort_order: str):
        """按可释放空间排序结果正确
        
        **Validates: Requirements 22.1**
        """
        sorted_groups = sort_groups(groups, "reclaimable_size", sort_order)
        
        # 验证排序正确性
        if len(sorted_groups) >= 2:
            for i in range(len(sorted_groups) - 1):
                if sort_order == "desc":
                    assert sorted_groups[i].reclaimable_size >= sorted_groups[i + 1].reclaimable_size
                else:
                    assert sorted_groups[i].reclaimable_size <= sorted_groups[i + 1].reclaimable_size
        
        # 验证元素不丢失
        assert len(sorted_groups) == len(groups)
        assert set(g.group_id for g in sorted_groups) == set(g.group_id for g in groups)
    
    @given(groups=groups_list_strategy(min_size=0, max_size=20), sort_order=sort_orders)
    @settings(max_examples=100)
    def test_sort_by_file_count(self, groups: List[DuplicateGroup], sort_order: str):
        """按文件数量排序结果正确
        
        **Validates: Requirements 22.2**
        """
        sorted_groups = sort_groups(groups, "file_count", sort_order)
        
        # 验证排序正确性
        if len(sorted_groups) >= 2:
            for i in range(len(sorted_groups) - 1):
                if sort_order == "desc":
                    assert sorted_groups[i].file_count >= sorted_groups[i + 1].file_count
                else:
                    assert sorted_groups[i].file_count <= sorted_groups[i + 1].file_count
        
        # 验证元素不丢失
        assert len(sorted_groups) == len(groups)
    
    @given(groups=groups_list_strategy(min_size=0, max_size=20), sort_order=sort_orders)
    @settings(max_examples=100)
    def test_sort_by_score_diff(self, groups: List[DuplicateGroup], sort_order: str):
        """按评分差排序结果正确
        
        **Validates: Requirements 22.3**
        """
        sorted_groups = sort_groups(groups, "score_diff", sort_order)
        
        def get_score_diff(g: DuplicateGroup) -> float:
            return (g.best_score or 0) - (g.worst_score or 0)
        
        # 验证排序正确性
        if len(sorted_groups) >= 2:
            for i in range(len(sorted_groups) - 1):
                diff_i = get_score_diff(sorted_groups[i])
                diff_next = get_score_diff(sorted_groups[i + 1])
                if sort_order == "desc":
                    assert diff_i >= diff_next
                else:
                    assert diff_i <= diff_next
        
        # 验证元素不丢失
        assert len(sorted_groups) == len(groups)
    
    @given(groups=groups_list_strategy(min_size=0, max_size=20), sort_order=sort_orders)
    @settings(max_examples=100)
    def test_sort_by_total_size(self, groups: List[DuplicateGroup], sort_order: str):
        """按总大小排序结果正确"""
        sorted_groups = sort_groups(groups, "total_size", sort_order)
        
        # 验证排序正确性
        if len(sorted_groups) >= 2:
            for i in range(len(sorted_groups) - 1):
                if sort_order == "desc":
                    assert sorted_groups[i].total_size >= sorted_groups[i + 1].total_size
                else:
                    assert sorted_groups[i].total_size <= sorted_groups[i + 1].total_size
        
        # 验证元素不丢失
        assert len(sorted_groups) == len(groups)
    
    @given(groups=groups_list_strategy(min_size=0, max_size=20))
    @settings(max_examples=50)
    def test_sort_preserves_elements(self, groups: List[DuplicateGroup]):
        """排序不改变元素集合"""
        for sort_by in ["reclaimable_size", "file_count", "score_diff", "total_size"]:
            for sort_order in ["asc", "desc"]:
                sorted_groups = sort_groups(groups, sort_by, sort_order)
                
                # 元素数量相同
                assert len(sorted_groups) == len(groups)
                
                # 元素集合相同
                original_ids = set(g.group_id for g in groups)
                sorted_ids = set(g.group_id for g in sorted_groups)
                assert original_ids == sorted_ids
    
    @given(groups=groups_list_strategy(min_size=0, max_size=20), sort_by=sort_fields)
    @settings(max_examples=50)
    def test_sort_idempotent(self, groups: List[DuplicateGroup], sort_by: str):
        """排序是幂等的（多次排序结果相同）"""
        sorted_once = sort_groups(groups, sort_by, "desc")
        sorted_twice = sort_groups(sorted_once, sort_by, "desc")
        
        # 两次排序结果相同
        assert len(sorted_once) == len(sorted_twice)
        for i in range(len(sorted_once)):
            assert sorted_once[i].group_id == sorted_twice[i].group_id


# =============================================================================
# Property 51: 筛选结果正确性
# =============================================================================

class TestFilteringCorrectness:
    """Property 51: 筛选结果正确性
    
    Validates: Requirements 22.4, 22.5, 22.6
    """
    
    @given(groups=groups_list_strategy(min_size=0, max_size=20), media_type=media_types)
    @settings(max_examples=100)
    def test_filter_by_media_type(self, groups: List[DuplicateGroup], media_type: str):
        """按媒体类型筛选结果正确
        
        **Validates: Requirements 22.4**
        """
        filtered = filter_groups(groups, media_type=media_type)
        
        # 所有结果都匹配筛选条件
        for g in filtered:
            assert g.media_type == media_type
        
        # 结果是原列表的子集
        assert len(filtered) <= len(groups)
        
        # 没有遗漏匹配的元素
        expected_count = sum(1 for g in groups if g.media_type == media_type)
        assert len(filtered) == expected_count
    
    @given(groups=groups_list_strategy(min_size=0, max_size=20), match_type=match_types)
    @settings(max_examples=100)
    def test_filter_by_match_type(self, groups: List[DuplicateGroup], match_type: str):
        """按匹配类型筛选结果正确
        
        **Validates: Requirements 22.5**
        """
        filtered = filter_groups(groups, match_type=match_type)
        
        # 所有结果都匹配筛选条件
        for g in filtered:
            assert g.match_type == match_type
        
        # 结果是原列表的子集
        assert len(filtered) <= len(groups)
        
        # 没有遗漏匹配的元素
        expected_count = sum(1 for g in groups if g.match_type == match_type)
        assert len(filtered) == expected_count
    
    @given(
        groups=groups_list_strategy(min_size=1, max_size=10),
        path_filter=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_/", min_size=1, max_size=10),
    )
    @settings(max_examples=100)
    def test_filter_by_path(self, groups: List[DuplicateGroup], path_filter: str):
        """按目录路径筛选结果正确
        
        **Validates: Requirements 22.6**
        """
        filtered = filter_groups(groups, path_filter=path_filter)
        
        path_filter_lower = path_filter.lower()
        
        # 所有结果都包含路径关键字
        for g in filtered:
            assert any(path_filter_lower in f.path.lower() for f in g.files)
        
        # 结果是原列表的子集
        assert len(filtered) <= len(groups)
        
        # 没有遗漏匹配的元素
        expected_count = sum(
            1 for g in groups
            if any(path_filter_lower in f.path.lower() for f in g.files)
        )
        assert len(filtered) == expected_count
    
    @given(
        groups=groups_list_strategy(min_size=0, max_size=20),
        media_type=st.one_of(st.none(), media_types),
        match_type=st.one_of(st.none(), match_types),
    )
    @settings(max_examples=100)
    def test_combined_filters(
        self,
        groups: List[DuplicateGroup],
        media_type: Optional[str],
        match_type: Optional[str],
    ):
        """组合筛选条件结果正确
        
        **Validates: Requirements 22.7**
        """
        filtered = filter_groups(groups, media_type=media_type, match_type=match_type)
        
        # 所有结果都满足所有筛选条件
        for g in filtered:
            if media_type:
                assert g.media_type == media_type
            if match_type:
                assert g.match_type == match_type
        
        # 结果是原列表的子集
        assert len(filtered) <= len(groups)
    
    @given(groups=groups_list_strategy(min_size=0, max_size=20))
    @settings(max_examples=50)
    def test_empty_filter_returns_all(self, groups: List[DuplicateGroup]):
        """空筛选条件返回所有元素"""
        filtered = filter_groups(groups)
        
        assert len(filtered) == len(groups)
        assert set(g.group_id for g in filtered) == set(g.group_id for g in groups)
    
    @given(groups=groups_list_strategy(min_size=0, max_size=20), media_type=media_types)
    @settings(max_examples=50)
    def test_filter_idempotent(self, groups: List[DuplicateGroup], media_type: str):
        """筛选是幂等的（多次筛选结果相同）"""
        filtered_once = filter_groups(groups, media_type=media_type)
        filtered_twice = filter_groups(filtered_once, media_type=media_type)
        
        # 两次筛选结果相同
        assert len(filtered_once) == len(filtered_twice)
        assert set(g.group_id for g in filtered_once) == set(g.group_id for g in filtered_twice)


# =============================================================================
# Combined Sort and Filter Tests
# =============================================================================

class TestSortAndFilter:
    """排序和筛选组合测试"""
    
    @given(
        groups=groups_list_strategy(min_size=0, max_size=20),
        media_type=st.one_of(st.none(), media_types),
        sort_by=sort_fields,
        sort_order=sort_orders,
    )
    @settings(max_examples=100)
    def test_filter_then_sort(
        self,
        groups: List[DuplicateGroup],
        media_type: Optional[str],
        sort_by: str,
        sort_order: str,
    ):
        """先筛选后排序结果正确"""
        # 先筛选
        filtered = filter_groups(groups, media_type=media_type)
        # 再排序
        sorted_groups = sort_groups(filtered, sort_by, sort_order)
        
        # 筛选条件仍然满足
        if media_type:
            for g in sorted_groups:
                assert g.media_type == media_type
        
        # 排序正确
        if len(sorted_groups) >= 2:
            reverse = sort_order == "desc"
            if sort_by == "reclaimable_size":
                for i in range(len(sorted_groups) - 1):
                    if reverse:
                        assert sorted_groups[i].reclaimable_size >= sorted_groups[i + 1].reclaimable_size
                    else:
                        assert sorted_groups[i].reclaimable_size <= sorted_groups[i + 1].reclaimable_size
    
    @given(
        groups=groups_list_strategy(min_size=0, max_size=20),
        sort_by=sort_fields,
        sort_order=sort_orders,
        media_type=st.one_of(st.none(), media_types),
    )
    @settings(max_examples=100)
    def test_sort_then_filter(
        self,
        groups: List[DuplicateGroup],
        sort_by: str,
        sort_order: str,
        media_type: Optional[str],
    ):
        """先排序后筛选结果正确"""
        # 先排序
        sorted_groups = sort_groups(groups, sort_by, sort_order)
        # 再筛选
        filtered = filter_groups(sorted_groups, media_type=media_type)
        
        # 筛选条件满足
        if media_type:
            for g in filtered:
                assert g.media_type == media_type
        
        # 相对顺序保持（筛选不改变顺序）
        sorted_ids = [g.group_id for g in sorted_groups]
        filtered_ids = [g.group_id for g in filtered]
        
        # 筛选后的顺序应该是排序后顺序的子序列
        sorted_idx = 0
        for fid in filtered_ids:
            while sorted_idx < len(sorted_ids) and sorted_ids[sorted_idx] != fid:
                sorted_idx += 1
            assert sorted_idx < len(sorted_ids), "筛选后的顺序应该保持排序顺序"
            sorted_idx += 1
