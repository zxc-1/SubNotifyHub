"""Property-based tests for anime detection module.

Tests:
- Japanese text detection (Requirement 17.3)
- Anime evidence detection (Requirement 17.1, 17.4)
- Title normalization (Requirement 17.2)
- Animation genre bonus (Requirement 17.5)
"""

from __future__ import annotations

import pytest
from hypothesis import given, strategies as st, settings, assume

from application.usecases.share_resolver.anime_detection import (
    is_japanese_text,
    has_cjk_characters,
    detect_anime_bilingual_evidence,
    detect_subgroup_tag,
    detect_anime_evidence,
    normalize_season_suffix,
    remove_subgroup_tags,
    normalize_anime_title,
    compute_anime_bonus,
    should_fetch_alternative_titles,
    extract_anime_title_from_filename,
    get_anime_detection_summary,
    ANIMATION_GENRE_ID,
)


# =============================================================================
# Strategies
# =============================================================================

# Japanese text with hiragana/katakana
japanese_text_strategy = st.sampled_from([
    "あいうえお",  # Hiragana
    "アイウエオ",  # Katakana
    "ひらがな",
    "カタカナ",
    "シーズン1",
    "エピソード",
])

# CJK text (Chinese)
cjk_text_strategy = st.sampled_from([
    "中文标题",
    "动漫",
    "第一季",
    "字幕组",
    "高清",
])

# Latin text (ASCII only)
latin_text_strategy = st.text(
    alphabet=st.characters(whitelist_categories=('L',), min_codepoint=0x0041, max_codepoint=0x007A),
    min_size=1,
    max_size=50,
)

# Anime filename patterns
anime_filename_strategy = st.sampled_from([
    "[SubGroup] Anime Title - 01 [1080p].mkv",
    "[字幕组] 动漫名称 - 01 [1080p].mkv",
    "【字幕组】动漫名称 - 01.mkv",
    "[Fansub] Show Name - 12 [720p][HEVC].mkv",
])

# Season suffix patterns
season_suffix_strategy = st.sampled_from([
    ("动漫名称 第一季", 1),
    ("动漫名称 第二季", 2),
    ("Anime Title Season 1", 1),
    ("Anime Title Season 2", 2),
    ("アニメ シーズン1", 1),
    ("Show S1", 1),
])


# =============================================================================
# Japanese Text Detection Tests (Requirement 17.3)
# =============================================================================

class TestJapaneseTextDetection:
    """Tests for Japanese text detection."""
    
    @settings(max_examples=100)
    @given(text=japanese_text_strategy)
    def test_detects_japanese_text(self, text: str):
        """
        **Feature: tmdb-recognition-optimization, Property 23: Anime Detection Accuracy**
        **Validates: Requirements 17.3**
        
        Japanese text (hiragana/katakana) SHALL be detected.
        """
        assert is_japanese_text(text) is True
    
    @settings(max_examples=100)
    @given(text=cjk_text_strategy)
    def test_cjk_not_detected_as_japanese(self, text: str):
        """CJK text (Chinese) SHALL NOT be detected as Japanese."""
        # Chinese characters are not hiragana/katakana
        assert is_japanese_text(text) is False
    
    @settings(max_examples=100)
    @given(text=latin_text_strategy)
    def test_latin_not_detected_as_japanese(self, text: str):
        """Latin text SHALL NOT be detected as Japanese."""
        assert is_japanese_text(text) is False
    
    def test_empty_string_not_japanese(self):
        """Empty string SHALL NOT be detected as Japanese."""
        assert is_japanese_text("") is False
        assert is_japanese_text(None) is False


class TestCJKCharacterDetection:
    """Tests for CJK character detection."""
    
    @settings(max_examples=100)
    @given(text=cjk_text_strategy)
    def test_detects_cjk_characters(self, text: str):
        """CJK characters SHALL be detected."""
        assert has_cjk_characters(text) is True
    
    @settings(max_examples=100)
    @given(text=latin_text_strategy)
    def test_latin_not_detected_as_cjk(self, text: str):
        """Latin text SHALL NOT be detected as CJK."""
        assert has_cjk_characters(text) is False
    
    def test_empty_string_not_cjk(self):
        """Empty string SHALL NOT be detected as CJK."""
        assert has_cjk_characters("") is False
        assert has_cjk_characters(None) is False


# =============================================================================
# Anime Bilingual Evidence Tests (Requirement 17.3)
# =============================================================================

class TestAnimeBilingualEvidence:
    """Tests for anime bilingual evidence detection."""
    
    def test_japanese_and_cjk_is_bilingual(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Anime Bilingual**
        **Validates: Requirements 17.3**
        
        Japanese + CJK evidence SHALL be detected as bilingual.
        """
        result = detect_anime_bilingual_evidence(
            hints=["アニメ", "动漫"],
            share_title="动漫名称",
            filename="[字幕组] アニメ - 01.mkv",
        )
        
        assert result["has_bilingual"] is True
        assert result["has_japanese"] is True
        assert result["has_cjk"] is True
    
    def test_cjk_only_not_bilingual(self):
        """CJK-only evidence SHALL NOT be bilingual."""
        result = detect_anime_bilingual_evidence(
            hints=["动漫", "中文"],
            share_title="动漫名称",
            filename="动漫.mkv",
        )
        
        assert result["has_bilingual"] is False
        assert result["has_cjk"] is True
    
    def test_japanese_only_not_bilingual(self):
        """Japanese-only evidence SHALL NOT be bilingual."""
        result = detect_anime_bilingual_evidence(
            hints=["アニメ", "ひらがな"],
            share_title="",
            filename="anime.mkv",
        )
        
        assert result["has_bilingual"] is False
        assert result["has_japanese"] is True


# =============================================================================
# Subgroup Tag Detection Tests (Requirement 17.4)
# =============================================================================

class TestSubgroupTagDetection:
    """Tests for subgroup tag detection."""
    
    @settings(max_examples=100)
    @given(subgroup=st.text(min_size=1, max_size=20, alphabet=st.characters(whitelist_categories=('L', 'N'))))
    def test_detects_bracket_subgroup(self, subgroup: str):
        """
        **Feature: tmdb-recognition-optimization, Property: Subgroup Detection**
        **Validates: Requirements 17.4**
        
        Subgroup tags in brackets SHALL be detected.
        """
        filename = f"[{subgroup}] Anime Title - 01.mkv"
        result = detect_subgroup_tag(filename)
        assert result == subgroup
    
    def test_detects_chinese_bracket_subgroup(self):
        """Chinese bracket subgroup tags SHALL be detected."""
        filename = "【字幕组】动漫名称 - 01.mkv"
        result = detect_subgroup_tag(filename)
        assert result == "字幕组"
    
    def test_no_subgroup_returns_none(self):
        """Files without subgroup tags SHALL return None."""
        filename = "Anime Title - 01.mkv"
        result = detect_subgroup_tag(filename)
        assert result is None
    
    def test_empty_string_returns_none(self):
        """Empty string SHALL return None."""
        assert detect_subgroup_tag("") is None
        assert detect_subgroup_tag(None) is None


# =============================================================================
# Anime Evidence Detection Tests (Requirement 17.1, 17.4)
# =============================================================================

class TestAnimeEvidenceDetection:
    """Tests for anime evidence detection."""
    
    @settings(max_examples=50)
    @given(filename=anime_filename_strategy)
    def test_detects_anime_filename_pattern(self, filename: str):
        """
        **Feature: tmdb-recognition-optimization, Property 23: Anime Detection Accuracy**
        **Validates: Requirements 17.1, 17.4**
        
        Anime filename patterns SHALL be detected.
        """
        result = detect_anime_evidence(filename, [])
        assert result["is_anime"] is True
        assert result["subgroup"] is not None
    
    def test_animation_genre_is_anime(self):
        """Animation genre ID SHALL indicate anime."""
        result = detect_anime_evidence(
            filename="regular_file.mkv",
            video_samples=[],
            genre_ids=[ANIMATION_GENRE_ID],
        )
        
        assert result["is_anime"] is True
        assert result["is_animation_genre"] is True
    
    def test_japanese_text_increases_confidence(self):
        """Japanese text SHALL increase anime confidence."""
        result = detect_anime_evidence(
            filename="アニメ - 01.mkv",
            video_samples=[],
        )
        
        assert result["has_japanese"] is True
        assert result["confidence"] > 0
    
    def test_regular_file_not_anime(self):
        """Regular files without anime markers SHALL NOT be anime."""
        result = detect_anime_evidence(
            filename="Movie.2024.1080p.mkv",
            video_samples=[],
        )
        
        assert result["is_anime"] is False
        assert result["confidence"] < 0.4
    
    def test_confidence_capped_at_one(self):
        """Confidence SHALL be capped at 1.0."""
        result = detect_anime_evidence(
            filename="[SubGroup] アニメ - 01 [1080p].mkv",
            video_samples=["[SubGroup] アニメ - 02.mkv"],
            genre_ids=[ANIMATION_GENRE_ID],
        )
        
        assert result["confidence"] <= 1.0


# =============================================================================
# Title Normalization Tests (Requirement 17.2)
# =============================================================================

class TestSeasonSuffixNormalization:
    """Tests for season suffix normalization."""
    
    @settings(max_examples=50)
    @given(data=season_suffix_strategy)
    def test_normalizes_season_suffix(self, data):
        """
        **Feature: tmdb-recognition-optimization, Property: Season Normalization**
        **Validates: Requirements 17.2**
        
        Season suffixes SHALL be normalized to standard form.
        """
        title, expected_season = data
        normalized, season_num = normalize_season_suffix(title)
        
        assert season_num == expected_season
        assert f"Season {expected_season}" in normalized
    
    def test_no_season_suffix_unchanged(self):
        """Titles without season suffix SHALL remain unchanged."""
        title = "Anime Title"
        normalized, season_num = normalize_season_suffix(title)
        
        assert normalized == title
        assert season_num is None
    
    def test_empty_string_unchanged(self):
        """Empty string SHALL remain unchanged."""
        normalized, season_num = normalize_season_suffix("")
        assert normalized == ""
        assert season_num is None


class TestSubgroupTagRemoval:
    """Tests for subgroup tag removal."""
    
    def test_removes_bracket_subgroup(self):
        """Bracket subgroup tags SHALL be removed."""
        title = "[SubGroup] Anime Title"
        result = remove_subgroup_tags(title)
        assert result == "Anime Title"
    
    def test_removes_chinese_bracket_subgroup(self):
        """Chinese bracket subgroup tags SHALL be removed."""
        title = "【字幕组】动漫名称"
        result = remove_subgroup_tags(title)
        assert result == "动漫名称"
    
    def test_no_subgroup_unchanged(self):
        """Titles without subgroup tags SHALL remain unchanged."""
        title = "Anime Title"
        result = remove_subgroup_tags(title)
        assert result == title


class TestAnimeTitleNormalization:
    """Tests for anime title normalization."""
    
    def test_normalizes_full_anime_title(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Title Normalization**
        **Validates: Requirements 17.2**
        
        Full anime titles SHALL be normalized.
        """
        title = "[SubGroup] 动漫名称 第一季"
        result = normalize_anime_title(title)
        
        assert "[SubGroup]" not in result
        assert "Season 1" in result
    
    def test_cleans_whitespace(self):
        """Whitespace SHALL be cleaned."""
        title = "  Anime   Title  "
        result = normalize_anime_title(title)
        assert result == "Anime Title"


# =============================================================================
# Animation Genre Bonus Tests (Requirement 17.5)
# =============================================================================

class TestAnimationGenreBonus:
    """Tests for animation genre bonus."""
    
    def test_anime_with_high_similarity_gets_bonus(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Anime Bonus**
        **Validates: Requirements 17.5**
        
        Anime with high similarity SHALL get +0.03 bonus.
        """
        candidate = {"genre_ids": [ANIMATION_GENRE_ID]}
        anime_evidence = {"is_anime": True}
        
        bonus = compute_anime_bonus(candidate, anime_evidence, title_similarity=0.90)
        assert bonus == 0.03
    
    def test_anime_with_low_similarity_no_bonus(self):
        """Anime with low similarity SHALL NOT get bonus."""
        candidate = {"genre_ids": [ANIMATION_GENRE_ID]}
        anime_evidence = {"is_anime": True}
        
        bonus = compute_anime_bonus(candidate, anime_evidence, title_similarity=0.80)
        assert bonus == 0.0
    
    def test_non_anime_no_bonus(self):
        """Non-anime content SHALL NOT get bonus."""
        candidate = {"genre_ids": [28]}  # Action genre
        anime_evidence = {"is_anime": False}
        
        bonus = compute_anime_bonus(candidate, anime_evidence, title_similarity=0.95)
        assert bonus == 0.0
    
    def test_anime_evidence_but_wrong_genre_no_bonus(self):
        """Anime evidence but wrong genre SHALL NOT get bonus."""
        candidate = {"genre_ids": [28]}  # Action genre
        anime_evidence = {"is_anime": True}
        
        bonus = compute_anime_bonus(candidate, anime_evidence, title_similarity=0.90)
        assert bonus == 0.0
    
    @settings(max_examples=100)
    @given(similarity=st.floats(min_value=0.0, max_value=1.0, allow_nan=False))
    def test_bonus_threshold_at_085(self, similarity: float):
        """Bonus threshold SHALL be at 0.85 similarity."""
        candidate = {"genre_ids": [ANIMATION_GENRE_ID]}
        anime_evidence = {"is_anime": True}
        
        bonus = compute_anime_bonus(candidate, anime_evidence, title_similarity=similarity)
        
        if similarity >= 0.85:
            assert bonus == 0.03
        else:
            assert bonus == 0.0


# =============================================================================
# Alternative Titles Fetch Tests (Requirement 17.1)
# =============================================================================

class TestAlternativeTitlesFetch:
    """Tests for alternative titles fetch decision."""
    
    def test_anime_evidence_should_fetch(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Alt Titles Fetch**
        **Validates: Requirements 17.1**
        
        Anime evidence SHALL trigger alternative titles fetch.
        """
        candidate = {"genre_ids": []}
        anime_evidence = {"is_anime": True}
        
        assert should_fetch_alternative_titles(candidate, anime_evidence) is True
    
    def test_animation_genre_should_fetch(self):
        """Animation genre SHALL trigger alternative titles fetch."""
        candidate = {"genre_ids": [ANIMATION_GENRE_ID]}
        anime_evidence = {"is_anime": False}
        
        assert should_fetch_alternative_titles(candidate, anime_evidence) is True
    
    def test_non_anime_should_not_fetch(self):
        """Non-anime content SHALL NOT trigger alternative titles fetch."""
        candidate = {"genre_ids": [28]}
        anime_evidence = {"is_anime": False}
        
        assert should_fetch_alternative_titles(candidate, anime_evidence) is False


# =============================================================================
# Title Extraction Tests
# =============================================================================

class TestAnimeTitleExtraction:
    """Tests for anime title extraction from filename."""
    
    @settings(max_examples=50)
    @given(filename=anime_filename_strategy)
    def test_extracts_title_from_anime_filename(self, filename: str):
        """Anime title SHALL be extracted from filename pattern."""
        result = extract_anime_title_from_filename(filename)
        assert result is not None
        assert len(result) > 0
    
    def test_regular_filename_returns_none(self):
        """Regular filenames SHALL return None."""
        result = extract_anime_title_from_filename("Movie.2024.1080p.mkv")
        assert result is None
    
    def test_empty_string_returns_none(self):
        """Empty string SHALL return None."""
        assert extract_anime_title_from_filename("") is None
        assert extract_anime_title_from_filename(None) is None


# =============================================================================
# Summary Function Tests
# =============================================================================

class TestAnimeDetectionSummary:
    """Tests for anime detection summary."""
    
    def test_returns_complete_summary(self):
        """Summary SHALL contain all detection results."""
        result = get_anime_detection_summary(
            filename="[SubGroup] アニメ - 01.mkv",
            video_samples=["[SubGroup] アニメ - 02.mkv"],
            hints=["动漫", "アニメ"],
            share_title="动漫名称",
        )
        
        assert "is_anime" in result
        assert "subgroup" in result
        assert "has_japanese" in result
        assert "bilingual" in result
        assert "extracted_title" in result
    
    def test_bilingual_detected_in_summary(self):
        """Bilingual evidence SHALL be detected in summary."""
        result = get_anime_detection_summary(
            filename="[字幕组] アニメ - 01.mkv",
            video_samples=[],
            hints=["动漫"],
            share_title="动漫名称",
        )
        
        assert result["bilingual"]["has_bilingual"] is True
