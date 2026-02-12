"""属性测试 - 质量评分器

Property 13: 正常影视质量评分排序
Property 14: 成人影视质量评分排序
Validates: Requirements 2.9, 2.10
"""

from __future__ import annotations

import pytest
from hypothesis import given, strategies as st, settings, assume

from services.dedup.models import (
    MediaFile,
    DuplicateGroup,
    ScoringConfig,
    NormalScoringWeights,
    AdultScoringWeights,
)
from services.dedup.core.quality_scorer import QualityScorer, get_scorer


# ============================================================================
# Strategies
# ============================================================================

safe_text = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"),
    min_size=1,
    max_size=50,
)


def make_media_file(
    resolution: str = None,
    codec: str = None,
    source: str = None,
    hdr_type: str = None,
    audio_format: str = None,
    subtitle_type: str = None,
    mosaic_status: str = None,
    studio: str = None,
    has_chinese_sub: bool = False,
    is_uncensored: bool = False,
    is_adult: bool = False,
    size: int = 1024 * 1024 * 100,  # 100MB
) -> MediaFile:
    """创建测试用媒体文件"""
    import uuid
    return MediaFile(
        file_id=str(uuid.uuid4()),
        path=f"/test/{resolution or 'unknown'}/{codec or 'unknown'}.mkv",
        name=f"test_{resolution}_{codec}.mkv",
        size=size,
        resolution=resolution,
        codec=codec,
        source=source,
        hdr_type=hdr_type,
        audio_format=audio_format,
        subtitle_type=subtitle_type,
        mosaic_status=mosaic_status,
        studio=studio,
        has_chinese_sub=has_chinese_sub,
        is_uncensored=is_uncensored,
        is_adult=is_adult,
    )


# ============================================================================
# Property Tests - 正常影视质量评分排序
# ============================================================================

class TestNormalMediaScoring:
    """正常影视评分测试"""
    
    def test_4k_higher_than_1080p(self):
        """
        **Validates: Requirements 2.9**
        
        Property 13: 4K 分辨率评分应高于 1080p
        """
        scorer = get_scorer()
        
        file_4k = make_media_file(resolution="4K", codec="HEVC", source="BluRay")
        file_1080p = make_media_file(resolution="1080p", codec="HEVC", source="BluRay")
        
        score_4k, details_4k = scorer.score_normal_media(file_4k)
        score_1080p, details_1080p = scorer.score_normal_media(file_1080p)
        
        assert score_4k > score_1080p, f"4K ({score_4k}) should be higher than 1080p ({score_1080p})"
        assert details_4k["分辨率"] > details_1080p["分辨率"]
    
    def test_1080p_higher_than_720p(self):
        """1080p 分辨率评分应高于 720p"""
        scorer = get_scorer()
        
        file_1080p = make_media_file(resolution="1080p", codec="AVC", source="WEB-DL")
        file_720p = make_media_file(resolution="720p", codec="AVC", source="WEB-DL")
        
        score_1080p, _ = scorer.score_normal_media(file_1080p)
        score_720p, _ = scorer.score_normal_media(file_720p)
        
        assert score_1080p > score_720p
    
    def test_hevc_higher_than_avc(self):
        """
        **Validates: Requirements 2.9**
        
        Property 13: HEVC 编码评分应高于 AVC
        """
        scorer = get_scorer()
        
        file_hevc = make_media_file(resolution="1080p", codec="HEVC", source="BluRay")
        file_avc = make_media_file(resolution="1080p", codec="AVC", source="BluRay")
        
        score_hevc, details_hevc = scorer.score_normal_media(file_hevc)
        score_avc, details_avc = scorer.score_normal_media(file_avc)
        
        assert score_hevc > score_avc, f"HEVC ({score_hevc}) should be higher than AVC ({score_avc})"
        assert details_hevc["编码"] > details_avc["编码"]
    
    def test_remux_higher_than_bluray(self):
        """
        **Validates: Requirements 2.9**
        
        Property 13: REMUX 来源评分应高于 BluRay
        """
        scorer = get_scorer()
        
        file_remux = make_media_file(resolution="1080p", codec="HEVC", source="REMUX")
        file_bluray = make_media_file(resolution="1080p", codec="HEVC", source="BluRay")
        
        score_remux, details_remux = scorer.score_normal_media(file_remux)
        score_bluray, details_bluray = scorer.score_normal_media(file_bluray)
        
        assert score_remux > score_bluray
        assert details_remux["来源"] > details_bluray["来源"]
    
    def test_bluray_higher_than_webdl(self):
        """BluRay 来源评分应高于 WEB-DL"""
        scorer = get_scorer()
        
        file_bluray = make_media_file(resolution="1080p", codec="HEVC", source="BluRay")
        file_webdl = make_media_file(resolution="1080p", codec="HEVC", source="WEB-DL")
        
        score_bluray, _ = scorer.score_normal_media(file_bluray)
        score_webdl, _ = scorer.score_normal_media(file_webdl)
        
        assert score_bluray > score_webdl
    
    def test_dolby_vision_higher_than_hdr10(self):
        """DolbyVision HDR 评分应高于 HDR10"""
        scorer = get_scorer()
        
        file_dv = make_media_file(resolution="4K", codec="HEVC", source="BluRay", hdr_type="DolbyVision")
        file_hdr10 = make_media_file(resolution="4K", codec="HEVC", source="BluRay", hdr_type="HDR10")
        
        score_dv, details_dv = scorer.score_normal_media(file_dv)
        score_hdr10, details_hdr10 = scorer.score_normal_media(file_hdr10)
        
        assert score_dv > score_hdr10
        assert details_dv["HDR"] > details_hdr10["HDR"]
    
    def test_truehd_atmos_higher_than_dts(self):
        """TrueHD.Atmos 音轨评分应高于 DTS"""
        scorer = get_scorer()
        
        file_atmos = make_media_file(resolution="4K", codec="HEVC", source="BluRay", audio_format="TrueHD.Atmos")
        file_dts = make_media_file(resolution="4K", codec="HEVC", source="BluRay", audio_format="DTS")
        
        score_atmos, details_atmos = scorer.score_normal_media(file_atmos)
        score_dts, details_dts = scorer.score_normal_media(file_dts)
        
        assert score_atmos > score_dts
        assert details_atmos["音轨"] > details_dts["音轨"]

    
    @given(st.integers(min_value=0, max_value=10**12))
    @settings(max_examples=50)
    def test_score_in_valid_range(self, size: int):
        """评分应在 0-100 范围内"""
        scorer = get_scorer()
        
        file = make_media_file(
            resolution="1080p",
            codec="HEVC",
            source="BluRay",
            size=size,
        )
        
        score, details = scorer.score_normal_media(file)
        assert 0 <= score <= 100
        assert all(0 <= v <= 100 for v in details.values())
    
    def test_returns_tuple_with_details(self):
        """评分应返回 (总分, 评分明细) 元组"""
        scorer = get_scorer()
        
        file = make_media_file(resolution="4K", codec="HEVC", source="REMUX")
        result = scorer.score_normal_media(file)
        
        assert isinstance(result, tuple)
        assert len(result) == 2
        
        total, details = result
        assert isinstance(total, float)
        assert isinstance(details, dict)
        
        # 检查必需的维度
        expected_keys = {"分辨率", "编码", "来源", "HDR", "音轨", "大小/发布组"}
        assert set(details.keys()) == expected_keys
    
    def test_custom_weights(self):
        """自定义权重应生效"""
        # 创建自定义权重配置
        custom_weights = NormalScoringWeights(
            resolution=50,  # 提高分辨率权重
            codec=10,
            source=10,
            hdr=10,
            audio=10,
            release_group=10,
        )
        config = ScoringConfig(normal_weights=custom_weights)
        scorer = QualityScorer(config)
        
        file_4k = make_media_file(resolution="4K", codec="AVC", source="WEB-DL")
        file_1080p = make_media_file(resolution="1080p", codec="HEVC", source="REMUX")
        
        score_4k, details_4k = scorer.score_normal_media(file_4k)
        score_1080p, details_1080p = scorer.score_normal_media(file_1080p)
        
        # 由于分辨率权重很高，4K 应该胜出
        assert details_4k["分辨率"] == 50.0  # 4K 满分
        assert details_1080p["分辨率"] < 50.0


# ============================================================================
# Property Tests - 成人影视质量评分排序
# ============================================================================

class TestAdultMediaScoring:
    """成人影视评分测试"""
    
    def test_chinese_sub_higher(self):
        """
        **Validates: Requirements 2.10**
        
        Property 14: 有中字的评分应高于无中字
        """
        scorer = get_scorer()
        
        file_with_sub = make_media_file(
            resolution="1080p",
            subtitle_type="中字",
            is_adult=True,
        )
        file_without_sub = make_media_file(
            resolution="1080p",
            subtitle_type="无字幕",
            is_adult=True,
        )
        
        score_with, details_with = scorer.score_adult_media(file_with_sub)
        score_without, details_without = scorer.score_adult_media(file_without_sub)
        
        assert score_with > score_without, f"With sub ({score_with}) should be higher than without ({score_without})"
        assert details_with["字幕"] > details_without["字幕"]
    
    def test_chinese_sub_embedded_highest(self):
        """中字内嵌评分应最高"""
        scorer = get_scorer()
        
        file_embedded = make_media_file(subtitle_type="中字内嵌", is_adult=True)
        file_external = make_media_file(subtitle_type="中字外挂", is_adult=True)
        file_simple = make_media_file(subtitle_type="中字", is_adult=True)
        
        score_embedded, _ = scorer.score_adult_media(file_embedded)
        score_external, _ = scorer.score_adult_media(file_external)
        score_simple, _ = scorer.score_adult_media(file_simple)
        
        assert score_embedded > score_external > score_simple
    
    def test_uncensored_higher(self):
        """
        **Validates: Requirements 2.10**
        
        Property 14: 无码的评分应高于有码
        """
        scorer = get_scorer()
        
        file_uncensored = make_media_file(
            resolution="1080p",
            mosaic_status="无码",
            is_adult=True,
        )
        file_censored = make_media_file(
            resolution="1080p",
            mosaic_status="有码",
            is_adult=True,
        )
        
        score_uncensored, details_uc = scorer.score_adult_media(file_uncensored)
        score_censored, details_c = scorer.score_adult_media(file_censored)
        
        assert score_uncensored > score_censored
        assert details_uc["马赛克"] > details_c["马赛克"]
    
    def test_hd_higher_than_sd(self):
        """高清评分应高于标清"""
        scorer = get_scorer()
        
        file_hd = make_media_file(resolution="1080p", is_adult=True)
        file_sd = make_media_file(resolution="480p", is_adult=True)
        
        score_hd, _ = scorer.score_adult_media(file_hd)
        score_sd, _ = scorer.score_adult_media(file_sd)
        
        assert score_hd > score_sd
    
    def test_chinese_sub_detection_from_path(self):
        """从路径检测中字"""
        scorer = get_scorer()
        
        # 路径包含中字标记
        file = MediaFile(
            file_id="test",
            path="/AV/SSIS-888-C.mp4",
            name="SSIS-888-C.mp4",
            size=1024 * 1024 * 100,
            is_adult=True,
        )
        
        score, details = scorer.score_adult_media(file)
        
        # 应该检测到中字并加分
        file_no_sub = MediaFile(
            file_id="test2",
            path="/AV/SSIS-888.mp4",
            name="SSIS-888.mp4",
            size=1024 * 1024 * 100,
            is_adult=True,
        )
        
        score_no_sub, details_no_sub = scorer.score_adult_media(file_no_sub)
        
        assert score > score_no_sub
        assert details["字幕"] > details_no_sub["字幕"]
    
    def test_studio_scoring(self):
        """片商评分测试"""
        scorer = get_scorer()
        
        file_s1 = make_media_file(studio="S1", is_adult=True)
        file_fc2 = make_media_file(studio="FC2", is_adult=True)
        
        score_s1, details_s1 = scorer.score_adult_media(file_s1)
        score_fc2, details_fc2 = scorer.score_adult_media(file_fc2)
        
        assert details_s1["片商"] > details_fc2["片商"]
    
    def test_returns_tuple_with_details(self):
        """成人内容评分应返回 (总分, 评分明细) 元组"""
        scorer = get_scorer()
        
        file = make_media_file(
            resolution="4K",
            subtitle_type="中字内嵌",
            mosaic_status="无码",
            is_adult=True,
        )
        result = scorer.score_adult_media(file)
        
        assert isinstance(result, tuple)
        assert len(result) == 2
        
        total, details = result
        assert isinstance(total, float)
        assert isinstance(details, dict)
        
        # 检查必需的维度
        expected_keys = {"字幕", "马赛克", "分辨率", "画质来源", "片商", "特殊标签"}
        assert set(details.keys()) == expected_keys
    
    @given(st.booleans(), st.booleans())
    @settings(max_examples=50)
    def test_adult_score_in_valid_range(self, has_sub: bool, is_uc: bool):
        """成人内容评分应在 0-100 范围内"""
        scorer = get_scorer()
        
        file = make_media_file(
            resolution="1080p",
            has_chinese_sub=has_sub,
            is_uncensored=is_uc,
            is_adult=True,
        )
        
        score, details = scorer.score_adult_media(file)
        assert 0 <= score <= 100
        assert all(0 <= v <= 100 for v in details.values())



# ============================================================================
# Property Tests - 推荐版本
# ============================================================================

class TestRecommendKeep:
    """推荐保留版本测试"""
    
    def test_recommend_highest_score(self):
        """
        **Validates: Requirements 2.8**
        
        Property 12: 应推荐评分最高的版本
        """
        scorer = get_scorer()
        
        files = [
            make_media_file(resolution="720p", codec="AVC"),
            make_media_file(resolution="1080p", codec="HEVC"),
            make_media_file(resolution="4K", codec="HEVC"),
        ]
        
        group = DuplicateGroup(
            group_id="test",
            media_title="Test Movie",
            media_id="tmdb:12345",
            media_type="movie",
            file_count=3,
            total_size=sum(f.size for f in files),
            reclaimable_size=0,
            files=files,
        )
        
        recommended = scorer.recommend_keep(group)
        
        # 应该推荐 4K HEVC 版本
        assert recommended.resolution == "4K"
        assert recommended.codec == "HEVC"
    
    def test_recommend_larger_file_on_tie(self):
        """评分相同时应推荐文件更大的版本"""
        scorer = get_scorer()
        
        files = [
            make_media_file(resolution="1080p", codec="HEVC", size=1024 * 1024 * 100),
            make_media_file(resolution="1080p", codec="HEVC", size=1024 * 1024 * 200),
        ]
        
        group = DuplicateGroup(
            group_id="test",
            media_title="Test Movie",
            media_id="tmdb:12345",
            media_type="movie",
            file_count=2,
            total_size=sum(f.size for f in files),
            reclaimable_size=0,
            files=files,
        )
        
        recommended = scorer.recommend_keep(group)
        
        # 应该推荐更大的文件
        assert recommended.size == 1024 * 1024 * 200
    
    def test_score_and_recommend_updates_group(self):
        """score_and_recommend 应更新重复组"""
        scorer = get_scorer()
        
        files = [
            make_media_file(resolution="720p", codec="AVC"),
            make_media_file(resolution="1080p", codec="HEVC"),
        ]
        
        group = DuplicateGroup(
            group_id="test",
            media_title="Test Movie",
            media_id="tmdb:12345",
            media_type="movie",
            file_count=2,
            total_size=sum(f.size for f in files),
            reclaimable_size=0,
            files=files,
        )
        
        updated = scorer.score_and_recommend(group)
        
        # 所有文件应有评分
        for f in updated.files:
            assert f.quality_score > 0
            assert f.score_breakdown is not None
            assert f.score_breakdown.total > 0
            assert len(f.score_breakdown.details) > 0
        
        # 应有且仅有一个推荐
        recommended_count = sum(1 for f in updated.files if f.is_recommended)
        assert recommended_count == 1
        
        # recommended_file_id 应被设置
        assert updated.recommended_file_id != ""
        
        # best_score 和 worst_score 应被设置
        assert updated.best_score > 0
        assert updated.worst_score > 0
        assert updated.best_score >= updated.worst_score
    
    def test_empty_group_raises_error(self):
        """空重复组应抛出错误"""
        scorer = get_scorer()
        
        group = DuplicateGroup(
            group_id="test",
            media_title="Test Movie",
            media_id="tmdb:12345",
            media_type="movie",
            file_count=0,
            total_size=0,
            reclaimable_size=0,
            files=[],
        )
        
        with pytest.raises(ValueError):
            scorer.recommend_keep(group)
    
    def test_score_breakdown_has_correct_fields(self):
        """评分明细应包含正确的字段"""
        scorer = get_scorer()
        
        # 正常影视
        normal_file = make_media_file(
            resolution="4K",
            codec="HEVC",
            source="REMUX",
            hdr_type="DolbyVision",
            audio_format="TrueHD.Atmos",
            is_adult=False,
        )
        
        group = DuplicateGroup(
            group_id="test",
            media_title="Test Movie",
            media_id="tmdb:12345",
            media_type="movie",
            file_count=1,
            total_size=normal_file.size,
            reclaimable_size=0,
            files=[normal_file],
        )
        
        updated = scorer.score_and_recommend(group)
        breakdown = updated.files[0].score_breakdown
        
        assert breakdown.resolution_score > 0
        assert breakdown.codec_score > 0
        assert breakdown.source_score > 0
        assert breakdown.hdr_score > 0
        assert breakdown.audio_score > 0
    
    def test_adult_score_breakdown_has_correct_fields(self):
        """成人内容评分明细应包含正确的字段"""
        scorer = get_scorer()
        
        adult_file = make_media_file(
            resolution="4K",
            subtitle_type="中字内嵌",
            mosaic_status="无码",
            studio="S1",
            is_adult=True,
        )
        
        group = DuplicateGroup(
            group_id="test",
            media_title="Test Adult",
            media_id="SSIS-123",
            media_type="adult",
            file_count=1,
            total_size=adult_file.size,
            reclaimable_size=0,
            files=[adult_file],
        )
        
        updated = scorer.score_and_recommend(group)
        breakdown = updated.files[0].score_breakdown
        
        assert breakdown.subtitle_score > 0
        assert breakdown.mosaic_score > 0
        assert breakdown.resolution_score > 0
        assert breakdown.studio_score > 0


# ============================================================================
# 单元测试 - 辅助函数
# ============================================================================

class TestHelperFunctions:
    """辅助函数测试"""
    
    def test_detect_resolution_from_path(self):
        """从路径检测分辨率"""
        from services.dedup.core.quality_scorer import _detect_resolution_from_path
        
        assert _detect_resolution_from_path("/movies/test.2160p.mkv") == "4K"
        assert _detect_resolution_from_path("/movies/test.4K.mkv") == "4K"
        assert _detect_resolution_from_path("/movies/test.1080p.mkv") == "1080p"
        assert _detect_resolution_from_path("/movies/test.720p.mkv") == "720p"
        assert _detect_resolution_from_path("/movies/test.mkv") is None
    
    def test_detect_codec_from_path(self):
        """从路径检测编码"""
        from services.dedup.core.quality_scorer import _detect_codec_from_path
        
        assert _detect_codec_from_path("/movies/test.x265.mkv") == "HEVC"
        assert _detect_codec_from_path("/movies/test.HEVC.mkv") == "HEVC"
        assert _detect_codec_from_path("/movies/test.x264.mkv") == "AVC"
        assert _detect_codec_from_path("/movies/test.mkv") is None
    
    def test_detect_source_from_path(self):
        """从路径检测来源"""
        from services.dedup.core.quality_scorer import _detect_source_from_path
        
        assert _detect_source_from_path("/movies/test.REMUX.mkv") == "REMUX"
        assert _detect_source_from_path("/movies/test.BluRay.mkv") == "BluRay"
        assert _detect_source_from_path("/movies/test.WEB-DL.mkv") == "WEB-DL"
        assert _detect_source_from_path("/movies/test.mkv") is None
    
    def test_detect_hdr_from_path(self):
        """从路径检测 HDR 类型"""
        from services.dedup.core.quality_scorer import _detect_hdr_from_path
        
        assert _detect_hdr_from_path("/movies/test.DV.mkv") == "DolbyVision"
        assert _detect_hdr_from_path("/movies/test.HDR10+.mkv") == "HDR10+"
        assert _detect_hdr_from_path("/movies/test.HDR10.mkv") == "HDR10"
        assert _detect_hdr_from_path("/movies/test.HDR.mkv") == "HDR"
        assert _detect_hdr_from_path("/movies/test.mkv") is None
    
    def test_detect_audio_from_path(self):
        """从路径检测音轨格式"""
        from services.dedup.core.quality_scorer import _detect_audio_from_path
        
        assert _detect_audio_from_path("/movies/test.TrueHD.Atmos.mkv") == "TrueHD.Atmos"
        assert _detect_audio_from_path("/movies/test.DTS-HD.MA.mkv") == "DTS-HD.MA"
        assert _detect_audio_from_path("/movies/test.FLAC.mkv") == "FLAC"
        assert _detect_audio_from_path("/movies/test.mkv") is None


# ============================================================================
# Property Tests - score() 自动选择策略
# ============================================================================

class TestAutoScoreSelection:
    """自动评分策略选择测试"""
    
    def test_auto_selects_normal_for_non_adult(self):
        """非成人内容应使用正常影视评分"""
        scorer = get_scorer()
        
        file = make_media_file(resolution="4K", codec="HEVC", is_adult=False)
        
        auto_score, auto_details = scorer.score(file)
        normal_score, normal_details = scorer.score_normal_media(file)
        
        assert auto_score == normal_score
        assert auto_details == normal_details
    
    def test_auto_selects_adult_for_adult_content(self):
        """成人内容应使用成人影视评分"""
        scorer = get_scorer()
        
        file = make_media_file(
            resolution="1080p",
            subtitle_type="中字",
            mosaic_status="无码",
            is_adult=True,
        )
        
        auto_score, auto_details = scorer.score(file)
        adult_score, adult_details = scorer.score_adult_media(file)
        
        assert auto_score == adult_score
        assert auto_details == adult_details
