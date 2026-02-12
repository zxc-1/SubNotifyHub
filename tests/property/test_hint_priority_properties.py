# -*- coding: utf-8 -*-
"""Property-based tests for hint priority and year extraction.

Tests:
- Property 15: Generic Title Detection (Requirement 11.1)
- Property 16: Garbage Hint Filtering (Requirement 11.4)
- Property 17: Year Extraction Multi-Format (Requirement 12.1)
"""
from __future__ import annotations

import re
from hypothesis import given, settings, assume, strategies as st

from application.usecases.share_resolver.hints import (
    _is_generic_share_title,
    _is_garbage_hint,
    _extract_strict_year,
    _prioritize_video_samples,
)
from application.usecases.share_resolver.constants import GENERIC_SHARE_TITLE_PATTERNS


# =============================================================================
# Strategies
# =============================================================================

# CJK character range for Chinese titles
cjk_chars = st.text(
    alphabet="".join(chr(c) for c in range(0x4E00, 0x9FFF + 1)),
    min_size=2,
    max_size=20,
)

# Latin characters for English titles
latin_chars = st.text(
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz ",
    min_size=3,
    max_size=30,
)

# Valid years (1900-2099)
valid_years = st.integers(min_value=1900, max_value=2099)

# Generic title keywords
generic_keywords = st.sampled_from([
    "合集", "全集", "资源", "分享", "打包",
    "collection", "complete", "pack",
    "1080p", "2160p", "4K", "HDR", "BDMV", "REMUX",
])

# Garbage hint patterns
garbage_hints = st.sampled_from([
    "mp4", "mkv", "avi", "mov", "wmv", "flv", "ts",
    ".mp4", ".mkv", ".avi",
    "123", "456", "789",
    "S01", "S02", "Season 1", "Season 2",
    "1.mp4", "52525.mkv",
])

# Video filename patterns
video_filename = st.builds(
    lambda title, season, episode, ext: f"{title.strip()}.S{season:02d}E{episode:02d}.{ext}",
    title=st.text(
        alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
        min_size=4,
        max_size=20,
    ).filter(lambda x: len(x.strip()) >= 4),
    season=st.integers(min_value=1, max_value=10),
    episode=st.integers(min_value=1, max_value=24),
    ext=st.sampled_from(["mkv", "mp4", "avi"]),
)


# =============================================================================
# Property 15: Generic Title Detection (Requirement 11.1)
# =============================================================================

class TestGenericTitleDetection:
    """
    **Feature: share-resolver-optimization, Property 15: Generic Title Detection**
    **Validates: Requirements 11.1**
    
    For any share_title matching generic patterns (e.g., "合集", "资源", "1080p"),
    the system SHALL prioritize video_samples over share_title in hints.
    """
    
    @settings(max_examples=20)
    @given(keyword=generic_keywords)
    def test_generic_keywords_detected(self, keyword: str):
        """
        **Feature: share-resolver-optimization, Property 15: Generic Title Detection**
        **Validates: Requirements 11.1**
        
        All defined generic keywords SHALL be detected as generic.
        """
        result = _is_generic_share_title(keyword)
        assert result is True, f"Expected {keyword!r} to be detected as generic"
    
    @settings(max_examples=20)
    @given(
        cjk_title=cjk_chars.filter(lambda x: len(x.strip()) >= 4),
    )
    def test_non_generic_cjk_not_detected(self, cjk_title: str):
        """
        **Feature: share-resolver-optimization, Property 15: Generic Title Detection**
        **Validates: Requirements 11.1**
        
        CJK titles without generic keywords SHALL NOT be detected as generic.
        """
        # Skip if title contains any generic pattern
        for pattern in GENERIC_SHARE_TITLE_PATTERNS:
            if pattern.search(cjk_title):
                assume(False)
        
        result = _is_generic_share_title(cjk_title)
        assert result is False, f"Expected {cjk_title!r} to NOT be generic"
    
    @settings(max_examples=20)
    @given(
        generic_title=generic_keywords,
        video_samples=st.lists(video_filename, min_size=1, max_size=3),
    )
    def test_generic_title_promotes_video_samples(
        self, generic_title: str, video_samples: list[str]
    ):
        """
        **Feature: share-resolver-optimization, Property 15: Generic Title Detection**
        **Validates: Requirements 11.1**
        
        When share_title is generic, video_samples SHALL be promoted to hints_main.
        """
        hints_main = [generic_title]
        hints_extra = list(video_samples)
        
        new_main, new_extra = _prioritize_video_samples(
            hints_main=hints_main,
            hints_extra=hints_extra,
            video_samples=video_samples,
            share_title=generic_title,
        )
        
        # At least one non-garbage sample should be promoted
        non_garbage = [s for s in video_samples if not _is_garbage_hint(s)]
        if non_garbage:
            promoted = [s for s in non_garbage[:3] if s in new_main]
            assert len(promoted) > 0, (
                f"Video samples should be promoted for generic title {generic_title!r}"
            )
    
    def test_empty_title_is_generic(self):
        """
        **Feature: share-resolver-optimization, Property 15: Generic Title Detection**
        **Validates: Requirements 11.1**
        
        Empty or whitespace-only titles SHALL be detected as generic.
        """
        assert _is_generic_share_title("") is True
        assert _is_generic_share_title("   ") is True
        assert _is_generic_share_title(None) is True
    
    @settings(max_examples=20)
    @given(short_title=st.text(alphabet="ab", min_size=1, max_size=2))
    def test_short_non_cjk_is_generic(self, short_title: str):
        """
        **Feature: share-resolver-optimization, Property 15: Generic Title Detection**
        **Validates: Requirements 11.1**
        
        Very short non-CJK titles (<=2 chars) SHALL be detected as generic.
        """
        assume(len(short_title.strip()) <= 2)
        assume(not re.search(r"[\u4e00-\u9fff]", short_title))
        
        result = _is_generic_share_title(short_title)
        assert result is True, f"Short non-CJK title {short_title!r} should be generic"


# =============================================================================
# Property 16: Garbage Hint Filtering (Requirement 11.4)
# =============================================================================

class TestGarbageHintFiltering:
    """
    **Feature: share-resolver-optimization, Property 16: Garbage Hint Filtering**
    **Validates: Requirements 11.4**
    
    For any hint that is pure digits, file extensions, or common tags,
    the _is_garbage_hint() function SHALL return True.
    """
    
    @settings(max_examples=20)
    @given(garbage=garbage_hints)
    def test_known_garbage_detected(self, garbage: str):
        """
        **Feature: share-resolver-optimization, Property 16: Garbage Hint Filtering**
        **Validates: Requirements 11.4**
        
        Known garbage patterns SHALL be detected.
        """
        result = _is_garbage_hint(garbage)
        assert result is True, f"Expected {garbage!r} to be garbage"
    
    @settings(max_examples=20)
    @given(digits=st.text(alphabet="0123456789", min_size=1, max_size=10))
    def test_pure_digits_is_garbage(self, digits: str):
        """
        **Feature: share-resolver-optimization, Property 16: Garbage Hint Filtering**
        **Validates: Requirements 11.4**
        
        Pure digit strings SHALL be detected as garbage.
        """
        result = _is_garbage_hint(digits)
        assert result is True, f"Pure digits {digits!r} should be garbage"
    
    @settings(max_examples=20)
    @given(ext=st.sampled_from(["mp4", "mkv", "avi", "mov", "wmv", "flv", "ts", "m2ts"]))
    def test_file_extensions_is_garbage(self, ext: str):
        """
        **Feature: share-resolver-optimization, Property 16: Garbage Hint Filtering**
        **Validates: Requirements 11.4**
        
        File extension tokens SHALL be detected as garbage.
        """
        result = _is_garbage_hint(ext)
        assert result is True, f"Extension {ext!r} should be garbage"
    
    @settings(max_examples=20)
    @given(
        season=st.integers(min_value=1, max_value=20),
    )
    def test_season_only_is_garbage(self, season: int):
        """
        **Feature: share-resolver-optimization, Property 16: Garbage Hint Filtering**
        **Validates: Requirements 11.4**
        
        Season-only tokens (S01, Season 1) SHALL be detected as garbage.
        """
        s_token = f"S{season:02d}"
        season_token = f"Season {season}"
        
        assert _is_garbage_hint(s_token) is True, f"{s_token!r} should be garbage"
        assert _is_garbage_hint(season_token) is True, f"{season_token!r} should be garbage"
    
    @settings(max_examples=20)
    @given(
        cjk_title=cjk_chars.filter(lambda x: len(x.strip()) >= 4),
    )
    def test_valid_cjk_not_garbage(self, cjk_title: str):
        """
        **Feature: share-resolver-optimization, Property 16: Garbage Hint Filtering**
        **Validates: Requirements 11.4**
        
        Valid CJK titles SHALL NOT be detected as garbage.
        """
        # Skip if title contains garbage keywords
        garbage_words = ["全集", "合集", "资源", "下载", "1080p", "2160p"]
        for word in garbage_words:
            if word in cjk_title:
                assume(False)
        
        result = _is_garbage_hint(cjk_title)
        assert result is False, f"Valid CJK title {cjk_title!r} should not be garbage"
    
    def test_empty_is_garbage(self):
        """
        **Feature: share-resolver-optimization, Property 16: Garbage Hint Filtering**
        **Validates: Requirements 11.4**
        
        Empty strings SHALL be detected as garbage.
        """
        assert _is_garbage_hint("") is True
        assert _is_garbage_hint("   ") is True
        assert _is_garbage_hint(None) is True
    
    @settings(max_examples=20)
    @given(
        num=st.integers(min_value=1, max_value=999999),
        ext=st.sampled_from(["mp4", "mkv", "avi"]),
    )
    def test_numbered_files_is_garbage(self, num: int, ext: str):
        """
        **Feature: share-resolver-optimization, Property 16: Garbage Hint Filtering**
        **Validates: Requirements 11.4**
        
        Numbered file patterns (0.mp4, 52525.mkv) SHALL be detected as garbage.
        """
        filename = f"{num}.{ext}"
        result = _is_garbage_hint(filename)
        assert result is True, f"Numbered file {filename!r} should be garbage"


# =============================================================================
# Property 17: Year Extraction Multi-Format (Requirement 12.1)
# =============================================================================

class TestYearExtractionMultiFormat:
    """
    **Feature: share-resolver-optimization, Property 17: Year Extraction Multi-Format**
    **Validates: Requirements 12.1**
    
    For any title containing a year in parentheses format (e.g., "(2025)", "（2025）", "[2025]"),
    the year extractor SHALL correctly extract the year.
    """
    
    @settings(max_examples=20)
    @given(
        cjk_title=cjk_chars.filter(lambda x: len(x.strip()) >= 2),
        year=valid_years,
    )
    def test_half_width_parentheses(self, cjk_title: str, year: int):
        """
        **Feature: share-resolver-optimization, Property 17: Year Extraction Multi-Format**
        **Validates: Requirements 12.1**
        
        Year in half-width parentheses: "剧名(2025)"
        """
        title = f"{cjk_title}({year})"
        result = _extract_strict_year(title)
        assert result == year, f"Expected {year} from {title!r}, got {result}"
    
    @settings(max_examples=20)
    @given(
        cjk_title=cjk_chars.filter(lambda x: len(x.strip()) >= 2),
        year=valid_years,
    )
    def test_full_width_parentheses(self, cjk_title: str, year: int):
        """
        **Feature: share-resolver-optimization, Property 17: Year Extraction Multi-Format**
        **Validates: Requirements 12.1**
        
        Year in full-width parentheses: "剧名（2025）"
        """
        title = f"{cjk_title}（{year}）"
        result = _extract_strict_year(title)
        assert result == year, f"Expected {year} from {title!r}, got {result}"
    
    @settings(max_examples=20)
    @given(
        cjk_title=cjk_chars.filter(lambda x: len(x.strip()) >= 2),
        year=valid_years,
    )
    def test_square_brackets(self, cjk_title: str, year: int):
        """
        **Feature: share-resolver-optimization, Property 17: Year Extraction Multi-Format**
        **Validates: Requirements 12.1**
        
        Year in square brackets: "剧名[2025]"
        """
        title = f"{cjk_title}[{year}]"
        result = _extract_strict_year(title)
        assert result == year, f"Expected {year} from {title!r}, got {result}"
    
    @settings(max_examples=20)
    @given(
        latin_title=latin_chars.filter(lambda x: len(x.strip()) >= 3),
        year=valid_years,
    )
    def test_non_cjk_returns_none(self, latin_title: str, year: int):
        """
        **Feature: share-resolver-optimization, Property 17: Year Extraction Multi-Format**
        **Validates: Requirements 12.1**
        
        Non-CJK titles SHALL return None (strict year requires CJK).
        """
        assume(not re.search(r"[\u4e00-\u9fff]", latin_title))
        
        title = f"{latin_title}({year})"
        result = _extract_strict_year(title)
        assert result is None, f"Non-CJK title {title!r} should return None"
    
    @settings(max_examples=20)
    @given(
        cjk_title=cjk_chars.filter(lambda x: len(x.strip()) >= 2),
    )
    def test_no_year_returns_none(self, cjk_title: str):
        """
        **Feature: share-resolver-optimization, Property 17: Year Extraction Multi-Format**
        **Validates: Requirements 12.1**
        
        CJK titles without year markers SHALL return None.
        """
        # Ensure no year pattern in title
        assume(not re.search(r"[（(]\s*(?:19|20)\d{2}\s*[）)]", cjk_title))
        assume(not re.search(r"\[\s*(?:19|20)\d{2}\s*\]", cjk_title))
        
        result = _extract_strict_year(cjk_title)
        assert result is None, f"Title without year {cjk_title!r} should return None"
    
    @settings(max_examples=20)
    @given(
        cjk_title=cjk_chars.filter(lambda x: len(x.strip()) >= 2),
        year=valid_years,
    )
    def test_year_extraction_deterministic(self, cjk_title: str, year: int):
        """
        **Feature: share-resolver-optimization, Property 17: Year Extraction Multi-Format**
        **Validates: Requirements 12.1**
        
        Year extraction SHALL be deterministic.
        """
        title = f"{cjk_title}({year})"
        result1 = _extract_strict_year(title)
        result2 = _extract_strict_year(title)
        assert result1 == result2, "Same input should produce same output"
    
    @settings(max_examples=20)
    @given(
        cjk_title=cjk_chars.filter(lambda x: len(x.strip()) >= 2),
        year=valid_years,
    )
    def test_year_with_spaces(self, cjk_title: str, year: int):
        """
        **Feature: share-resolver-optimization, Property 17: Year Extraction Multi-Format**
        **Validates: Requirements 12.1**
        
        Year with surrounding spaces SHALL be extracted: "剧名( 2025 )"
        """
        title = f"{cjk_title}( {year} )"
        result = _extract_strict_year(title)
        assert result == year, f"Expected {year} from {title!r}, got {result}"
    
    def test_year_range_19xx_20xx(self):
        """
        **Feature: share-resolver-optimization, Property 17: Year Extraction Multi-Format**
        **Validates: Requirements 12.4**
        
        Year extractor SHALL handle both 19xx and 20xx ranges.
        """
        # 19xx range
        assert _extract_strict_year("老电影(1999)") == 1999
        assert _extract_strict_year("经典(1950)") == 1950
        
        # 20xx range
        assert _extract_strict_year("新剧(2025)") == 2025
        assert _extract_strict_year("未来(2099)") == 2099
        
        # Invalid years should not match
        assert _extract_strict_year("测试(1899)") is None  # Too old
        assert _extract_strict_year("测试(2100)") is None  # Too new
