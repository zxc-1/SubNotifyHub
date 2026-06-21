"""属性测试 - 重复检测器

Property 6: 重复分组正确性
Property 6.1: SHA1 重复组正确性
Property 6.2: SHA1 优先级正确性
Property 7: 媒体标识匹配策略正确性
Property 8: 成人内容检测正确性
Property 9: 番号提取正确性
Property 12: 推荐版本存在性
Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5, 2.8, 11.1, 11.6, 11.10
"""

from __future__ import annotations

import uuid
from typing import List

from hypothesis import given, settings
from hypothesis import strategies as st

from services.dedup.core.duplicate_detector import (
    DetectionResult,
    DuplicateDetector,
    get_duplicate_detector,
)
from services.dedup.models import (
    DetectorConfig,
    MediaFile,
)

# ============================================================================
# Strategies
# ============================================================================

safe_text = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"),
    min_size=1,
    max_size=50,
)

sha1_hash = st.text(
    alphabet="0123456789abcdef",
    min_size=40,
    max_size=40,
)


def make_media_file(
    file_id: str = None,
    path: str = "/test/file.mkv",
    name: str = "file.mkv",
    size: int = 1024 * 1024 * 100,
    sha1: str = None,
    media_id: str = None,
    resolution: str = None,
    codec: str = None,
    source: str = None,
    is_adult: bool = False,
) -> MediaFile:
    """创建测试用媒体文件"""
    return MediaFile(
        file_id=file_id or str(uuid.uuid4()),
        path=path,
        name=name,
        size=size,
        sha1=sha1,
        media_id=media_id,
        resolution=resolution,
        codec=codec,
        source=source,
        is_adult=is_adult,
    )


# ============================================================================
# Property 6: 重复分组正确性
# ============================================================================


class TestDuplicateGrouping:
    """重复分组正确性测试"""

    def test_empty_files_returns_empty_result(self):
        """
        **Validates: Requirements 2.1**

        Property 6: 空文件列表应返回空结果
        """
        detector = DuplicateDetector()
        result = detector.detect([])

        assert isinstance(result, DetectionResult)
        assert len(result.groups) == 0
        assert result.total_files == 0
        assert result.duplicate_files == 0
        assert result.reclaimable_size == 0

    def test_single_file_no_duplicates(self):
        """单个文件不应形成重复组"""
        detector = DuplicateDetector()
        files = [make_media_file()]

        result = detector.detect(files)

        assert len(result.groups) == 0
        assert result.total_files == 1
        assert result.duplicate_files == 0

    def test_unique_files_no_duplicates(self):
        """完全不同的文件不应形成重复组（禁用相似度匹配时）"""
        # 禁用相似度匹配，只使用 SHA1 和媒体 ID 匹配
        config = DetectorConfig(enable_similarity_match=False)
        detector = DuplicateDetector(config=config)
        files = [
            make_media_file(sha1="a" * 40, path="/movie1.mkv"),
            make_media_file(sha1="b" * 40, path="/movie2.mkv"),
            make_media_file(sha1="c" * 40, path="/movie3.mkv"),
        ]

        result = detector.detect(files)

        assert len(result.groups) == 0
        assert result.total_files == 3
        assert result.duplicate_files == 0


# ============================================================================
# Property 6.1: SHA1 重复组正确性
# ============================================================================


class TestSHA1Grouping:
    """SHA1 重复组正确性测试"""

    def test_sha1_exact_match(self):
        """
        **Validates: Requirements 11.1**

        Property 6.1: 相同 SHA1 的文件应被分到同一组
        """
        detector = DuplicateDetector()
        same_sha1 = "a" * 40

        files = [
            make_media_file(sha1=same_sha1, path="/copy1.mkv", size=100),
            make_media_file(sha1=same_sha1, path="/copy2.mkv", size=100),
        ]

        result = detector.detect(files)

        assert len(result.groups) == 1
        assert result.groups[0].file_count == 2
        assert result.groups[0].is_exact_duplicate is True
        assert result.groups[0].match_type == "sha1"

    def test_sha1_multiple_groups(self):
        """多个不同 SHA1 应形成多个组"""
        detector = DuplicateDetector()

        files = [
            make_media_file(sha1="a" * 40, path="/movie1_copy1.mkv"),
            make_media_file(sha1="a" * 40, path="/movie1_copy2.mkv"),
            make_media_file(sha1="b" * 40, path="/movie2_copy1.mkv"),
            make_media_file(sha1="b" * 40, path="/movie2_copy2.mkv"),
        ]

        result = detector.detect(files)

        assert len(result.groups) == 2
        assert all(g.is_exact_duplicate for g in result.groups)

    @given(st.lists(sha1_hash, min_size=2, max_size=10, unique=True))
    @settings(max_examples=20)
    def test_sha1_grouping_property(self, sha1_list: List[str]):
        """SHA1 分组属性测试"""
        detector = DuplicateDetector()

        # 每个 SHA1 创建 2 个文件
        files = []
        for i, sha1 in enumerate(sha1_list):
            files.append(make_media_file(sha1=sha1, path=f"/movie{i}_copy1.mkv"))
            files.append(make_media_file(sha1=sha1, path=f"/movie{i}_copy2.mkv"))

        result = detector.detect(files)

        # 应该有 len(sha1_list) 个重复组
        assert len(result.groups) == len(sha1_list)
        # 每个组应该有 2 个文件
        assert all(g.file_count == 2 for g in result.groups)


# ============================================================================
# Property 6.2: SHA1 优先级正确性
# ============================================================================


class TestSHA1Priority:
    """SHA1 优先级正确性测试"""

    def test_sha1_takes_priority_over_media_id(self):
        """
        **Validates: Requirements 11.6**

        Property 6.2: SHA1 匹配应优先于媒体 ID 匹配
        """
        detector = DuplicateDetector()

        # 两个文件有相同 SHA1 但不同媒体 ID
        files = [
            make_media_file(
                sha1="a" * 40,
                media_id="tmdb:111",
                path="/movie1.mkv",
            ),
            make_media_file(
                sha1="a" * 40,
                media_id="tmdb:222",
                path="/movie2.mkv",
            ),
        ]

        result = detector.detect(files)

        # 应该按 SHA1 分组，而不是媒体 ID
        assert len(result.groups) == 1
        assert result.groups[0].match_type == "sha1"
        assert result.groups[0].is_exact_duplicate is True

    def test_media_id_used_when_no_sha1(self):
        """无 SHA1 时使用媒体 ID 匹配"""
        detector = DuplicateDetector()

        files = [
            make_media_file(
                sha1=None,
                media_id="tmdb:12345",
                path="/movie_1080p.mkv",
            ),
            make_media_file(
                sha1=None,
                media_id="tmdb:12345",
                path="/movie_4k.mkv",
            ),
        ]

        result = detector.detect(files)

        assert len(result.groups) == 1
        assert result.groups[0].match_type == "media_id"
        assert result.groups[0].is_exact_duplicate is False


# ============================================================================
# Property 7: 媒体标识匹配策略正确性
# ============================================================================


class TestMediaIdMatching:
    """媒体标识匹配策略正确性测试"""

    def test_tmdb_id_matching(self):
        """
        **Validates: Requirements 2.2**

        Property 7: 相同 TMDB ID 的文件应被分到同一组
        """
        detector = DuplicateDetector()

        files = [
            make_media_file(
                media_id="tmdb:12345",
                path="/Movie (2024) {tmdb-12345}/Movie.1080p.mkv",
                resolution="1080p",
            ),
            make_media_file(
                media_id="tmdb:12345",
                path="/Movie (2024) {tmdb-12345}/Movie.4K.mkv",
                resolution="4K",
            ),
        ]

        result = detector.detect(files)

        assert len(result.groups) == 1
        assert result.groups[0].file_count == 2

    def test_code_matching(self):
        """
        **Validates: Requirements 2.3**

        相同番号的文件应被分到同一组
        """
        detector = DuplicateDetector()

        files = [
            make_media_file(
                path="/AV/SSIS-888/SSIS-888.1080p.mp4",
                is_adult=True,
            ),
            make_media_file(
                path="/AV/SSIS-888/SSIS-888.4K.mp4",
                is_adult=True,
            ),
        ]

        result = detector.detect(files)

        # 应该通过番号匹配形成一个组
        assert len(result.groups) == 1

    def test_different_media_ids_separate_groups(self):
        """不同媒体 ID 应形成不同的组"""
        detector = DuplicateDetector()

        files = [
            make_media_file(media_id="tmdb:111", path="/movie1_copy1.mkv"),
            make_media_file(media_id="tmdb:111", path="/movie1_copy2.mkv"),
            make_media_file(media_id="tmdb:222", path="/movie2_copy1.mkv"),
            make_media_file(media_id="tmdb:222", path="/movie2_copy2.mkv"),
        ]

        result = detector.detect(files)

        assert len(result.groups) == 2


# ============================================================================
# Property 8: 成人内容检测正确性
# ============================================================================


class TestAdultContentDetection:
    """成人内容检测正确性测试"""

    def test_adult_flag_preserved(self):
        """
        **Validates: Requirements 2.4**

        Property 8: 成人内容标记应被保留
        """
        detector = DuplicateDetector()

        files = [
            make_media_file(
                sha1="a" * 40,
                path="/AV/SSIS-888.mp4",
                is_adult=True,
            ),
            make_media_file(
                sha1="a" * 40,
                path="/AV/SSIS-888_copy.mp4",
                is_adult=True,
            ),
        ]

        result = detector.detect(files)

        assert len(result.groups) == 1
        assert result.groups[0].media_type == "adult"

    def test_adult_detection_from_path(self):
        """从路径检测成人内容"""
        detector = DuplicateDetector()

        # 使用番号格式的路径
        files = [
            make_media_file(
                sha1="a" * 40,
                path="/AV/SSIS-888/SSIS-888.mp4",
                name="SSIS-888.mp4",
                is_adult=False,  # 初始为 False
            ),
            make_media_file(
                sha1="a" * 40,
                path="/AV/SSIS-888/SSIS-888_copy.mp4",
                name="SSIS-888_copy.mp4",
                is_adult=False,
            ),
        ]

        result = detector.detect(files)

        # 应该自动检测为成人内容
        assert len(result.groups) == 1
        # 文件的 is_adult 标记应该被更新
        for f in result.groups[0].files:
            assert f.is_adult is True


# ============================================================================
# Property 9: 番号提取正确性
# ============================================================================


class TestCodeExtraction:
    """番号提取正确性测试"""

    def test_standard_code_formats(self):
        """
        **Validates: Requirements 2.5**

        Property 9: 标准番号格式应被正确提取
        """
        detector = DuplicateDetector()

        # 测试各种番号格式 - 每个番号创建两个文件
        test_cases = [
            ("/AV/SSIS-888/SSIS-888.mp4", "/AV/SSIS-888/SSIS-888_copy.mp4"),
            ("/AV/ABP-123/ABP-123.mp4", "/AV/ABP-123/ABP-123_copy.mp4"),
            ("/AV/MIDE-999/MIDE-999.mp4", "/AV/MIDE-999/MIDE-999_copy.mp4"),
            ("/AV/IPX-456/IPX-456.mp4", "/AV/IPX-456/IPX-456_copy.mp4"),
        ]

        for path1, path2 in test_cases:
            files = [
                make_media_file(path=path1, name=path1.split("/")[-1]),
                make_media_file(path=path2, name=path2.split("/")[-1]),
            ]

            result = detector.detect(files)

            # 应该通过番号匹配形成一个组
            assert len(result.groups) == 1, f"路径 {path1} 应该形成一个重复组"


# ============================================================================
# Property 12: 推荐版本存在性
# ============================================================================


class TestRecommendedVersion:
    """推荐版本存在性测试"""

    def test_recommended_version_exists(self):
        """
        **Validates: Requirements 2.8**

        Property 12: 每个重复组应有且仅有一个推荐版本
        """
        detector = DuplicateDetector()

        files = [
            make_media_file(
                sha1="a" * 40,
                path="/movie_720p.mkv",
                resolution="720p",
                size=1024 * 1024 * 100,
            ),
            make_media_file(
                sha1="a" * 40,
                path="/movie_1080p.mkv",
                resolution="1080p",
                size=1024 * 1024 * 200,
            ),
            make_media_file(
                sha1="a" * 40,
                path="/movie_4k.mkv",
                resolution="4K",
                size=1024 * 1024 * 500,
            ),
        ]

        result = detector.detect(files)

        assert len(result.groups) == 1
        group = result.groups[0]

        # 检查推荐版本
        recommended_count = sum(1 for f in group.files if f.is_recommended)
        assert recommended_count == 1, "应该有且仅有一个推荐版本"

        # 推荐版本应该是评分最高的
        recommended = next(f for f in group.files if f.is_recommended)
        assert recommended.file_id == group.recommended_file_id

    def test_recommended_version_has_highest_score(self):
        """推荐版本应该是评分最高的"""
        detector = DuplicateDetector()

        files = [
            make_media_file(
                sha1="a" * 40,
                path="/movie_720p.mkv",
                resolution="720p",
                codec="AVC",
            ),
            make_media_file(
                sha1="a" * 40,
                path="/movie_4k.mkv",
                resolution="4K",
                codec="HEVC",
            ),
        ]

        result = detector.detect(files)

        assert len(result.groups) == 1
        group = result.groups[0]

        recommended = next(f for f in group.files if f.is_recommended)
        non_recommended = [f for f in group.files if not f.is_recommended]

        # 推荐版本的评分应该最高
        for f in non_recommended:
            assert recommended.quality_score >= f.quality_score

    @given(st.integers(min_value=2, max_value=10))
    @settings(max_examples=20)
    def test_exactly_one_recommended_per_group(self, file_count: int):
        """每个组应该恰好有一个推荐版本"""
        detector = DuplicateDetector()
        same_sha1 = "a" * 40

        files = [
            make_media_file(
                sha1=same_sha1,
                path=f"/movie_copy{i}.mkv",
                size=1024 * 1024 * (100 + i * 10),
            )
            for i in range(file_count)
        ]

        result = detector.detect(files)

        assert len(result.groups) == 1
        group = result.groups[0]

        recommended_count = sum(1 for f in group.files if f.is_recommended)
        assert recommended_count == 1


# ============================================================================
# 统计信息测试
# ============================================================================


class TestStatistics:
    """统计信息测试"""

    def test_reclaimable_size_calculation(self):
        """可释放空间计算正确性"""
        detector = DuplicateDetector()

        files = [
            make_media_file(sha1="a" * 40, size=100),
            make_media_file(sha1="a" * 40, size=200),
            make_media_file(sha1="a" * 40, size=300),
        ]

        result = detector.detect(files)

        assert len(result.groups) == 1
        group = result.groups[0]

        # 总大小 = 100 + 200 + 300 = 600
        assert group.total_size == 600

        # 可释放空间 = 总大小 - 推荐版本大小
        recommended = next(f for f in group.files if f.is_recommended)
        expected_reclaimable = 600 - recommended.size
        assert group.reclaimable_size == expected_reclaimable

    def test_duplicate_files_count(self):
        """重复文件计数正确性"""
        detector = DuplicateDetector()

        files = [
            make_media_file(sha1="a" * 40, path="/movie1_copy1.mkv"),
            make_media_file(sha1="a" * 40, path="/movie1_copy2.mkv"),
            make_media_file(sha1="b" * 40, path="/movie2_copy1.mkv"),
            make_media_file(sha1="b" * 40, path="/movie2_copy2.mkv"),
            make_media_file(sha1="b" * 40, path="/movie2_copy3.mkv"),
            make_media_file(sha1="c" * 40, path="/unique.mkv"),  # 唯一文件
        ]

        result = detector.detect(files)

        assert result.total_files == 6
        assert result.duplicate_files == 5  # 2 + 3 = 5 个重复文件
        assert len(result.groups) == 2


# ============================================================================
# 配置测试
# ============================================================================


class TestDetectorConfig:
    """检测器配置测试"""

    def test_sha1_match_can_be_disabled(self):
        """SHA1 匹配可以禁用"""
        config = DetectorConfig(enable_sha1_match=False, enable_media_id_match=False, enable_similarity_match=False)
        detector = DuplicateDetector(config=config)

        files = [
            make_media_file(sha1="a" * 40, path="/copy1.mkv", size=100),
            make_media_file(sha1="a" * 40, path="/copy2.mkv", size=100),
        ]

        result = detector.detect(files)

        assert len(result.groups) == 0
        assert result.total_files == 2
        assert result.duplicate_files == 0

    def test_media_id_match_can_be_disabled(self):
        """媒体 ID 匹配可以禁用"""
        config = DetectorConfig(enable_sha1_match=False, enable_media_id_match=False, enable_similarity_match=False)
        detector = DuplicateDetector(config=config)

        files = [
            make_media_file(sha1=None, media_id="tmdb:12345", path="/movie_1080p.mkv"),
            make_media_file(sha1=None, media_id="tmdb:12345", path="/movie_4k.mkv"),
        ]

        result = detector.detect(files)

        assert len(result.groups) == 0
        assert result.total_files == 2
        assert result.duplicate_files == 0

    def test_similarity_match_enabled_by_default(self):
        """相似度匹配默认启用"""
        config = DetectorConfig()
        assert config.enable_similarity_match is True

    def test_similarity_match_can_be_disabled(self):
        """相似度匹配可以禁用"""
        config = DetectorConfig(enable_similarity_match=False)
        detector = DuplicateDetector(config=config)

        # 创建相似文件名的文件（不同 SHA1，无媒体 ID）
        files = [
            make_media_file(sha1="a" * 40, path="/Movie.2024.1080p.mkv", name="Movie.2024.1080p.mkv"),
            make_media_file(sha1="b" * 40, path="/Movie.2024.4K.mkv", name="Movie.2024.4K.mkv"),
        ]

        result = detector.detect(files)

        # 禁用相似度匹配后，不应检测到重复
        assert len(result.groups) == 0


# ============================================================================
# 全局单例测试
# ============================================================================


class TestGlobalSingleton:
    """全局单例测试"""

    def test_get_duplicate_detector_returns_instance(self):
        """get_duplicate_detector 应返回实例"""
        detector1 = get_duplicate_detector()
        detector2 = get_duplicate_detector()

        # 两次调用应该返回相同类型的实例
        assert isinstance(detector1, DuplicateDetector)
        assert isinstance(detector2, DuplicateDetector)
