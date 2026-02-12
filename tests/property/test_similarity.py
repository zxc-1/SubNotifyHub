"""相似度匹配器属性测试

Property 27: 相似度匹配阈值正确性
Property 28: 文件大小差异阈值正确性
"""

from __future__ import annotations

import uuid
from typing import List

import pytest
from hypothesis import given, settings, strategies as st, assume

from services.dedup.core.similarity import (
    SimilarityMatcher,
    SimilarMatch,
    SimilarGroup,
    get_similarity_matcher,
)
from services.dedup.models import MediaFile


# ============================================================================
# Strategies
# ============================================================================

def media_file_strategy(
    name: st.SearchStrategy[str] = st.text(min_size=1, max_size=100),
    size: st.SearchStrategy[int] = st.integers(min_value=1, max_value=10_000_000_000),
) -> st.SearchStrategy[MediaFile]:
    """生成 MediaFile 对象的策略"""
    return st.builds(
        MediaFile,
        file_id=st.uuids().map(str),
        path=st.text(min_size=1, max_size=200).map(lambda x: f"/media/{x}"),
        name=name,
        size=size,
    )


def filename_strategy() -> st.SearchStrategy[str]:
    """生成合理文件名的策略"""
    base_names = st.sampled_from([
        "Movie.Title",
        "TV.Show.S01E01",
        "Film.Name",
        "Series.Episode",
        "Documentary.Part1",
    ])
    resolutions = st.sampled_from(["", ".2160p", ".1080p", ".720p", ".480p"])
    codecs = st.sampled_from(["", ".HEVC", ".x264", ".AVC", ".x265"])
    sources = st.sampled_from(["", ".BluRay", ".WEB-DL", ".REMUX", ".HDTV"])
    extensions = st.sampled_from([".mkv", ".mp4", ".avi"])
    
    return st.tuples(base_names, resolutions, codecs, sources, extensions).map(
        lambda t: "".join(t)
    )


# ============================================================================
# Property 27: 相似度匹配阈值正确性
# ============================================================================

class TestProperty27SimilarityThreshold:
    """Property 27: 相似度匹配阈值正确性
    
    *For any* 相似度匹配结果，返回的相似度值应大于等于配置的阈值（默认 0.8），
    且相似度值应在 0-1 范围内。
    
    **Validates: Requirements 11.3, 11.5**
    """
    
    @given(st.floats(min_value=0.0, max_value=1.0))
    @settings(max_examples=100)
    def test_similarity_value_in_valid_range(self, threshold: float):
        """相似度值应在 0-1 范围内
        
        **Validates: Requirements 11.5**
        """
        matcher = SimilarityMatcher(threshold=threshold)
        
        # 测试各种文件名组合
        test_cases = [
            ("Movie.2160p.HEVC.mkv", "Movie.1080p.x264.mkv"),
            ("Film.Name.BluRay.mkv", "Film.Name.WEB-DL.mp4"),
            ("completely_different", "totally_unrelated"),
            ("same_name.mkv", "same_name.mkv"),
            ("", "something"),
        ]
        
        for name1, name2 in test_cases:
            similarity = matcher.calculate_similarity(name1, name2)
            assert 0.0 <= similarity <= 1.0, (
                f"Similarity {similarity} out of range for '{name1}' vs '{name2}'"
            )
    
    @given(
        st.floats(min_value=0.1, max_value=0.9),
        st.lists(media_file_strategy(name=filename_strategy()), min_size=2, max_size=10),
    )
    @settings(max_examples=100)
    def test_find_similar_respects_threshold(
        self,
        threshold: float,
        files: List[MediaFile],
    ):
        """find_similar 返回的匹配应满足阈值要求
        
        **Validates: Requirements 11.3**
        """
        assume(len(files) >= 2)
        assume(all(f.name for f in files))
        
        matcher = SimilarityMatcher(threshold=threshold)
        target = files[0]
        candidates = files[1:]
        
        matches = matcher.find_similar(target, candidates)
        
        for match in matches:
            assert match.similarity >= threshold, (
                f"Match similarity {match.similarity} below threshold {threshold}"
            )
            assert 0.0 <= match.similarity <= 1.0, (
                f"Match similarity {match.similarity} out of valid range"
            )
    
    @given(st.floats(min_value=0.0, max_value=1.0))
    @settings(max_examples=50)
    def test_identical_names_have_similarity_one(self, threshold: float):
        """相同文件名的相似度应为 1.0
        
        **Validates: Requirements 11.5**
        """
        matcher = SimilarityMatcher(threshold=threshold)
        
        test_names = [
            "Movie.Title.2160p.HEVC.mkv",
            "simple_name.mp4",
            "中文电影名.mkv",
        ]
        
        for name in test_names:
            similarity = matcher.calculate_similarity(name, name)
            assert similarity == 1.0, (
                f"Identical name '{name}' should have similarity 1.0, got {similarity}"
            )
    
    @given(st.floats(min_value=0.0, max_value=1.0))
    @settings(max_examples=50)
    def test_empty_names_have_zero_similarity(self, threshold: float):
        """空文件名的相似度应为 0.0
        
        **Validates: Requirements 11.5**
        """
        matcher = SimilarityMatcher(threshold=threshold)
        
        assert matcher.calculate_similarity("", "something") == 0.0
        assert matcher.calculate_similarity("something", "") == 0.0
        assert matcher.calculate_similarity("", "") == 0.0
    
    @given(
        st.floats(min_value=0.5, max_value=0.9),
        st.lists(media_file_strategy(name=filename_strategy()), min_size=3, max_size=8),
    )
    @settings(max_examples=100)
    def test_group_by_similarity_respects_threshold(
        self,
        threshold: float,
        files: List[MediaFile],
    ):
        """group_by_similarity 返回的组内相似度应满足阈值
        
        **Validates: Requirements 11.3**
        """
        assume(len(files) >= 3)
        assume(all(f.name for f in files))
        
        matcher = SimilarityMatcher(threshold=threshold)
        groups = matcher.group_by_similarity(files)
        
        for group in groups:
            for match in group.files:
                assert 0.0 <= match.similarity <= 1.0, (
                    f"Group match similarity {match.similarity} out of range"
                )
                # 组内第一个文件相似度为 1.0（自身）
                # 其他文件相似度应 >= threshold
                if match.similarity < 1.0:
                    assert match.similarity >= threshold, (
                        f"Group match similarity {match.similarity} below threshold {threshold}"
                    )


# ============================================================================
# Property 28: 文件大小差异阈值正确性
# ============================================================================

class TestProperty28SizeDiffThreshold:
    """Property 28: 文件大小差异阈值正确性
    
    *For any* 重复组，组内文件的大小差异应不超过配置的阈值（默认 50%），
    除非使用相似度匹配。
    
    **Validates: Requirements 11.4**
    """
    
    @given(
        st.floats(min_value=0.1, max_value=0.9),
        st.integers(min_value=1000, max_value=1_000_000_000),
    )
    @settings(max_examples=100)
    def test_size_diff_within_threshold_passes(
        self,
        size_diff_threshold: float,
        base_size: int,
    ):
        """大小差异在阈值内的文件应能匹配
        
        **Validates: Requirements 11.4**
        """
        matcher = SimilarityMatcher(
            threshold=0.5,  # 低阈值确保名称匹配
            size_diff_threshold=size_diff_threshold,
        )
        
        # 创建大小差异在阈值内的文件
        diff_ratio = size_diff_threshold * 0.5  # 一半的阈值
        size2 = int(base_size * (1 + diff_ratio))
        
        file1 = MediaFile(
            file_id=str(uuid.uuid4()),
            path="/media/movie.mkv",
            name="Movie.Title.2160p.mkv",
            size=base_size,
        )
        file2 = MediaFile(
            file_id=str(uuid.uuid4()),
            path="/media/movie2.mkv",
            name="Movie.Title.1080p.mkv",
            size=size2,
        )
        
        matches = matcher.find_similar(file1, [file2])
        
        # 如果名称相似度足够，应该能匹配
        similarity = matcher.calculate_similarity(file1.name, file2.name)
        if similarity >= matcher.threshold:
            assert len(matches) > 0, (
                f"Files with size diff {diff_ratio:.2%} within threshold "
                f"{size_diff_threshold:.2%} should match"
            )
    
    @given(
        st.floats(min_value=0.1, max_value=0.4),
        st.integers(min_value=1000, max_value=100_000_000),
    )
    @settings(max_examples=100)
    def test_size_diff_exceeds_threshold_fails(
        self,
        size_diff_threshold: float,
        base_size: int,
    ):
        """大小差异超过阈值的文件不应匹配
        
        **Validates: Requirements 11.4**
        """
        matcher = SimilarityMatcher(
            threshold=0.3,  # 低阈值确保名称匹配
            size_diff_threshold=size_diff_threshold,
        )
        
        # 创建大小差异明显超过阈值的文件
        # 使用 3 倍阈值确保超过
        diff_ratio = size_diff_threshold * 3
        size2 = int(base_size * (1 + diff_ratio))
        
        file1 = MediaFile(
            file_id=str(uuid.uuid4()),
            path="/media/movie.mkv",
            name="Same.Movie.Name.mkv",
            size=base_size,
        )
        file2 = MediaFile(
            file_id=str(uuid.uuid4()),
            path="/media/movie2.mkv",
            name="Same.Movie.Name.mkv",
            size=size2,
        )
        
        matches = matcher.find_similar(file1, [file2])
        
        # 即使名称完全相同，大小差异超过阈值也不应匹配
        # 计算实际差异比例
        actual_diff = abs(size2 - base_size) / max(size2, base_size)
        assert len(matches) == 0, (
            f"Files with size diff {actual_diff:.2%} exceeding threshold "
            f"{size_diff_threshold:.2%} should not match"
        )
    
    @given(st.floats(min_value=0.1, max_value=0.9))
    @settings(max_examples=50)
    def test_zero_size_files_always_pass_size_check(self, size_diff_threshold: float):
        """大小为 0 的文件应跳过大小检查
        
        **Validates: Requirements 11.4**
        """
        matcher = SimilarityMatcher(
            threshold=0.3,
            size_diff_threshold=size_diff_threshold,
        )
        
        file1 = MediaFile(
            file_id=str(uuid.uuid4()),
            path="/media/movie.mkv",
            name="Same.Movie.mkv",
            size=0,
        )
        file2 = MediaFile(
            file_id=str(uuid.uuid4()),
            path="/media/movie2.mkv",
            name="Same.Movie.mkv",
            size=1_000_000_000,
        )
        
        # 大小为 0 时应跳过大小检查
        matches = matcher.find_similar(file1, [file2])
        # 名称相同，应该匹配（跳过大小检查）
        assert len(matches) > 0, "Zero-size files should bypass size check"


# ============================================================================
# Additional Tests
# ============================================================================

class TestSimilarityMatcherBasics:
    """相似度匹配器基础测试"""
    
    def test_threshold_validation(self):
        """阈值应在有效范围内"""
        with pytest.raises(ValueError):
            SimilarityMatcher(threshold=-0.1)
        with pytest.raises(ValueError):
            SimilarityMatcher(threshold=1.1)
        with pytest.raises(ValueError):
            SimilarityMatcher(size_diff_threshold=-0.1)
        with pytest.raises(ValueError):
            SimilarityMatcher(size_diff_threshold=1.1)
    
    def test_normalize_name_removes_markers(self):
        """标准化应去除常见标记"""
        matcher = SimilarityMatcher()
        
        # 分辨率
        assert "2160p" not in matcher._normalize_name("Movie.2160p.mkv")
        assert "1080p" not in matcher._normalize_name("Movie.1080p.mkv")
        
        # 编码
        assert "hevc" not in matcher._normalize_name("Movie.HEVC.mkv")
        assert "x264" not in matcher._normalize_name("Movie.x264.mkv")
        
        # 来源
        assert "bluray" not in matcher._normalize_name("Movie.BluRay.mkv")
        assert "web-dl" not in matcher._normalize_name("Movie.WEB-DL.mkv")
    
    def test_levenshtein_distance_basic(self):
        """Levenshtein 距离基础测试"""
        matcher = SimilarityMatcher()
        
        # 相同字符串
        assert matcher._levenshtein_distance("abc", "abc") == 0
        
        # 单字符差异
        assert matcher._levenshtein_distance("abc", "abd") == 1
        assert matcher._levenshtein_distance("abc", "ab") == 1
        assert matcher._levenshtein_distance("abc", "abcd") == 1
        
        # 完全不同
        assert matcher._levenshtein_distance("abc", "xyz") == 3
    
    def test_get_similarity_matcher_singleton(self):
        """全局单例应返回相同实例"""
        matcher1 = get_similarity_matcher()
        matcher2 = get_similarity_matcher()
        assert matcher1 is matcher2
    
    @given(st.lists(media_file_strategy(name=filename_strategy()), min_size=0, max_size=5))
    @settings(max_examples=50)
    def test_group_by_similarity_handles_empty_and_small_lists(
        self,
        files: List[MediaFile],
    ):
        """group_by_similarity 应正确处理空列表和小列表"""
        matcher = SimilarityMatcher(threshold=0.8)
        groups = matcher.group_by_similarity(files)
        
        # 结果应该是列表
        assert isinstance(groups, list)
        
        # 每个组应该有有效的结构
        for group in groups:
            assert isinstance(group, SimilarGroup)
            assert group.group_id
            assert isinstance(group.files, list)
            assert 0.0 <= group.avg_similarity <= 1.0
