# -*- coding: utf-8 -*-
"""Property tests for subtitle group detection.

**Feature: share-resolver-optimization, Property 7: Subtitle Group Detection**
**Feature: share-resolver-optimization, Property 8: Subtitle Group Metadata Extraction**

These tests verify that subtitle group detection works correctly.
"""
from __future__ import annotations

import pytest
from hypothesis import given, settings, assume
import hypothesis.strategies as st
from typing import List, Optional

from application.usecases.share_resolver.hints import (
    SubtitleGroupInfo,
    SUBTITLE_GROUPS,
    detect_subtitle_group,
    extract_all_subtitle_groups,
    get_subtitle_group_quality_score,
    is_anime_subtitle_group,
)


# =============================================================================
# Strategies
# =============================================================================

# Known subtitle group names
known_group_strategy = st.sampled_from(list(SUBTITLE_GROUPS.keys()))

# Text with subtitle group tag
def make_tagged_text(group_name: str, format_type: str) -> str:
    """Create text with subtitle group tag in specified format."""
    if format_type == "bracket":
        return f"[{group_name}] Show.S01E01.mkv"
    elif format_type == "chinese_bracket":
        return f"【{group_name}】剧名.第01集.mkv"
    elif format_type == "at":
        return f"Show.S01E01.mkv @{group_name}"
    elif format_type == "paren":
        return f"({group_name}) Show.S01E01.mkv"
    else:
        return f"[{group_name}] Show.S01E01.mkv"

tag_format_strategy = st.sampled_from(["bracket", "chinese_bracket", "at", "paren"])

# Sample filenames with known groups
sample_filename_strategy = st.sampled_from([
    "[CASO] 大主宰 - 01 [1080p].mkv",
    "[ANi] 三体 - 01 [1080p].mkv",
    "[VCB-Studio] 流浪地球 [1080p].mkv",
    "【人人影视】权力的游戏.S01E01.mkv",
    "[FZSD] 琅琊榜.第01集.mkv",
    "[SubsPlease] Anime - 01 (1080p).mkv",
    "[Lilith-Raws] Show - 01 [1080p].mkv",
    "Show.S01E01.1080p.WEB-DL.mkv",  # No group
    "Movie.2024.1080p.BluRay.mkv",   # No group
])


# =============================================================================
# Property 7: Subtitle Group Detection
# =============================================================================

class TestSubtitleGroupDetection:
    """
    **Feature: share-resolver-optimization, Property 7: Subtitle Group Detection**
    
    Tests that subtitle group detection correctly identifies known groups.
    """

    @settings(max_examples=20)
    @given(group_name=known_group_strategy, format_type=tag_format_strategy)
    def test_detect_known_group_various_formats(self, group_name: str, format_type: str):
        """Known groups are detected in various tag formats."""
        # Skip Chinese bracket format for non-CJK group names
        if format_type == "chinese_bracket" and not any(
            '\u4e00' <= c <= '\u9fff' for c in group_name
        ):
            # Chinese brackets work for ASCII names too
            pass
        
        text = make_tagged_text(group_name, format_type)
        result = detect_subtitle_group(text)
        
        # Should detect the group
        assert result is not None, f"Should detect {group_name} in format {format_type}"
        assert result.name == group_name, f"Should return correct group name"

    @settings(max_examples=20)
    @given(group_name=known_group_strategy)
    def test_detect_group_case_insensitive(self, group_name: str):
        """Group detection is case-insensitive."""
        # Test lowercase
        text_lower = f"[{group_name.lower()}] Show.mkv"
        result_lower = detect_subtitle_group(text_lower)
        
        # Test uppercase
        text_upper = f"[{group_name.upper()}] Show.mkv"
        result_upper = detect_subtitle_group(text_upper)
        
        # Both should detect the same group
        if result_lower is not None:
            assert result_lower.name == group_name
        if result_upper is not None:
            assert result_upper.name == group_name

    def test_detect_group_with_alias(self):
        """Groups are detected by their aliases."""
        # VCB-Studio has alias "VCB"
        result = detect_subtitle_group("[VCB] Show.mkv")
        assert result is not None
        assert result.name == "VCB-Studio"
        
        # 人人影视 has alias "YYeTs"
        result = detect_subtitle_group("[YYeTs] Show.mkv")
        assert result is not None
        assert result.name == "人人影视"

    def test_detect_no_group(self):
        """Returns None when no group is found."""
        result = detect_subtitle_group("Show.S01E01.1080p.WEB-DL.mkv")
        assert result is None
        
        result = detect_subtitle_group("")
        assert result is None
        
        result = detect_subtitle_group(None)
        assert result is None

    def test_detect_unknown_group(self):
        """Returns None for unknown group tags."""
        result = detect_subtitle_group("[UnknownGroup123] Show.mkv")
        assert result is None

    @settings(max_examples=20)
    @given(text=st.text(min_size=0, max_size=200))
    def test_detect_never_crashes(self, text: str):
        """Detection never crashes on arbitrary input."""
        try:
            result = detect_subtitle_group(text)
            assert result is None or isinstance(result, SubtitleGroupInfo)
        except Exception as e:
            pytest.fail(f"Detection crashed on input: {text[:50]}... Error: {e}")


# =============================================================================
# Property 8: Subtitle Group Metadata Extraction
# =============================================================================

class TestSubtitleGroupMetadataExtraction:
    """
    **Feature: share-resolver-optimization, Property 8: Subtitle Group Metadata Extraction**
    
    Tests that subtitle group metadata is correctly extracted.
    """

    @settings(max_examples=20)
    @given(group_name=known_group_strategy)
    def test_metadata_completeness(self, group_name: str):
        """All metadata fields are present for known groups."""
        info = SUBTITLE_GROUPS[group_name]
        
        assert info.name == group_name
        assert info.quality in ("standard", "high", "premium")
        assert isinstance(info.region, str) and len(info.region) >= 2
        assert isinstance(info.tags, list)
        assert isinstance(info.aliases, list)

    @settings(max_examples=20)
    @given(group_name=known_group_strategy)
    def test_quality_score_valid(self, group_name: str):
        """Quality score is valid for all known groups."""
        info = SUBTITLE_GROUPS[group_name]
        score = get_subtitle_group_quality_score(info)
        
        assert 0.0 <= score <= 1.0
        
        # Verify score matches quality tier
        if info.quality == "premium":
            assert score == 1.0
        elif info.quality == "high":
            assert score == 0.7
        elif info.quality == "standard":
            assert score == 0.4

    def test_quality_score_none(self):
        """Quality score is 0 for None input."""
        assert get_subtitle_group_quality_score(None) == 0.0

    def test_anime_group_detection(self):
        """Anime groups are correctly identified."""
        # Known anime groups
        anime_groups = ["CASO", "ANi", "VCB-Studio", "Lilith-Raws", "LoliHouse"]
        for name in anime_groups:
            info = SUBTITLE_GROUPS.get(name)
            if info:
                assert is_anime_subtitle_group(info), f"{name} should be anime group"
        
        # Non-anime groups
        non_anime_groups = ["CMCT", "CHD", "RARBG"]
        for name in non_anime_groups:
            info = SUBTITLE_GROUPS.get(name)
            if info:
                assert not is_anime_subtitle_group(info), f"{name} should not be anime group"

    def test_anime_group_none(self):
        """is_anime_subtitle_group returns False for None."""
        assert is_anime_subtitle_group(None) is False


# =============================================================================
# Extract All Subtitle Groups
# =============================================================================

class TestExtractAllSubtitleGroups:
    """Tests for extract_all_subtitle_groups function."""

    def test_extract_multiple_groups(self):
        """Extracts multiple groups from multiple texts."""
        texts = [
            "[CASO] Show1.mkv",
            "[ANi] Show2.mkv",
            "[VCB-Studio] Show3.mkv",
        ]
        result = extract_all_subtitle_groups(texts)
        
        assert len(result) == 3
        names = {info.name for info in result}
        assert "CASO" in names
        assert "ANi" in names
        assert "VCB-Studio" in names

    def test_extract_deduplicates(self):
        """Same group appearing multiple times is deduplicated."""
        texts = [
            "[CASO] Show1.mkv",
            "[CASO] Show2.mkv",
            "[CASO] Show3.mkv",
        ]
        result = extract_all_subtitle_groups(texts)
        
        assert len(result) == 1
        assert result[0].name == "CASO"

    def test_extract_empty_list(self):
        """Returns empty list for empty input."""
        assert extract_all_subtitle_groups([]) == []
        assert extract_all_subtitle_groups(None) == []

    def test_extract_no_groups(self):
        """Returns empty list when no groups found."""
        texts = [
            "Show.S01E01.1080p.mkv",
            "Movie.2024.BluRay.mkv",
        ]
        result = extract_all_subtitle_groups(texts)
        assert result == []

    @settings(max_examples=20)
    @given(texts=st.lists(st.text(min_size=0, max_size=100), min_size=0, max_size=20))
    def test_extract_never_crashes(self, texts: List[str]):
        """Extraction never crashes on arbitrary input."""
        try:
            result = extract_all_subtitle_groups(texts)
            assert isinstance(result, list)
            for item in result:
                assert isinstance(item, SubtitleGroupInfo)
        except Exception as e:
            pytest.fail(f"Extraction crashed. Error: {e}")


# =============================================================================
# Integration Tests
# =============================================================================

class TestSubtitleGroupIntegration:
    """Integration tests for subtitle group detection."""

    def test_real_world_filenames(self):
        """Test with real-world filename patterns."""
        test_cases = [
            ("[CASO] 大主宰 - 01 [1080p][AVC AAC][简繁内封字幕].mkv", "CASO"),
            ("[ANi] 三体 - 01 [1080p][Baha][WEB-DL][AAC AVC][CHT].mp4", "ANi"),
            ("[VCB-Studio] 流浪地球 [Ma10p_1080p][x265_flac].mkv", "VCB-Studio"),
            ("【人人影视】权力的游戏.Game.of.Thrones.S01E01.中英字幕.mkv", "人人影视"),
            ("[FZSD] 琅琊榜.Nirvana.in.Fire.E01.2015.WEB-DL.4K.H265.AAC.mkv", "FZSD"),
            ("[SubsPlease] Anime Name - 01 (1080p) [ABC123].mkv", "SubsPlease"),
            ("[Lilith-Raws] Show Name - 01 [Baha][WEB-DL][1080p][AVC AAC].mp4", "Lilith-Raws"),
        ]
        
        for filename, expected_group in test_cases:
            result = detect_subtitle_group(filename)
            assert result is not None, f"Should detect group in: {filename}"
            assert result.name == expected_group, f"Expected {expected_group}, got {result.name}"

    def test_premium_groups_have_high_score(self):
        """Premium groups have quality score of 1.0."""
        premium_groups = [name for name, info in SUBTITLE_GROUPS.items() if info.quality == "premium"]
        
        for name in premium_groups:
            info = SUBTITLE_GROUPS[name]
            score = get_subtitle_group_quality_score(info)
            assert score == 1.0, f"{name} should have score 1.0"

    def test_all_groups_have_valid_region(self):
        """All groups have valid region codes."""
        valid_regions = {"CN", "JP", "KR", "TW", "HK", "EN", "US"}
        
        for name, info in SUBTITLE_GROUPS.items():
            assert info.region in valid_regions, f"{name} has invalid region: {info.region}"
