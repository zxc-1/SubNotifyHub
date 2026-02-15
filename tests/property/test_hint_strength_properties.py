"""Property-based tests for hint strength detection module.

Tests:
- Technical tag detection (Requirement 19.5)
- Fast hint strength detection (Requirement 19.1, 19.2, 19.4)
- Evidence level adjustment
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from application.usecases.share_resolver.hint_strength import (
    MIN_CJK_TITLE_LENGTH,
    compute_evidence_level_from_hint_strength,
    contains_only_technical_tags,
    count_cjk_characters,
    detect_technical_tags,
    evaluate_hint_strength,
    get_hint_strength_summary,
    has_cjk_characters,
    is_fast_hint_strong,
)

# =============================================================================
# Strategies
# =============================================================================

# Technical tag strings
technical_tag_strategy = st.sampled_from(
    [
        "1080p",
        "720p",
        "2160p",
        "4k",
        "x264",
        "x265",
        "hevc",
        "h264",
        "h265",
        "webrip",
        "bluray",
        "hdtv",
        "bdrip",
        "hdr",
        "dv",
        "dolby vision",
        "bdmv",
        "stream",
        "playlist",
    ]
)

# Strong CJK titles (>= 4 chars)
strong_cjk_strategy = st.sampled_from(
    [
        "肖申克的救赎",
        "盗梦空间",
        "星际穿越",
        "复仇者联盟",
        "流浪地球",
    ]
)

# Weak CJK titles (< 4 chars)
weak_cjk_strategy = st.sampled_from(
    [
        "爱",
        "家",
        "她",
    ]
)

# Strong Latin titles (>= 6 chars, no technical tags)
strong_latin_strategy = st.sampled_from(
    [
        "Inception",
        "Interstellar",
        "The Shawshank Redemption",
        "The Dark Knight",
        "Pulp Fiction",
    ]
)

# Technical-only strings
technical_only_strategy = st.sampled_from(
    [
        "1080p",
        "1080p.x264",
        "bluray.1080p",
        "x265",
        "bdmv",
        "stream",
    ]
)


# =============================================================================
# Technical Tag Detection Tests (Requirement 19.5)
# =============================================================================


class TestTechnicalTagDetection:
    """Tests for technical tag detection."""

    @settings(max_examples=100)
    @given(tag=technical_tag_strategy)
    def test_detects_technical_tags(self, tag: str):
        """
        **Feature: tmdb-recognition-optimization, Property 26: Fast Hint Strength Detection**
        **Validates: Requirements 19.5**

        Technical tags SHALL be detected.
        """
        result = detect_technical_tags(f"Movie Title {tag}")
        assert result["has_technical_tags"] is True
        assert len(result["matched_tags"]) > 0

    def test_no_technical_tags_in_clean_title(self):
        """Clean titles SHALL NOT have technical tags detected."""
        result = detect_technical_tags("The Shawshank Redemption")
        assert result["has_technical_tags"] is False
        assert result["tag_count"] == 0

    def test_empty_string_no_tags(self):
        """Empty string SHALL have no technical tags."""
        result = detect_technical_tags("")
        assert result["has_technical_tags"] is False
        assert result["tag_count"] == 0

    def test_multiple_tags_counted(self):
        """Multiple technical tags SHALL be counted."""
        result = detect_technical_tags("Movie.1080p.x264.BluRay")
        assert result["has_technical_tags"] is True
        assert result["tag_count"] >= 3


class TestContainsOnlyTechnicalTags:
    """Tests for technical-only content detection."""

    @settings(max_examples=50)
    @given(text=technical_only_strategy)
    def test_detects_technical_only_content(self, text: str):
        """
        **Feature: tmdb-recognition-optimization, Property: Technical Only Detection**
        **Validates: Requirements 19.5**

        Technical-only content SHALL be detected.
        """
        assert contains_only_technical_tags(text) is True

    @settings(max_examples=50)
    @given(title=strong_cjk_strategy)
    def test_cjk_titles_not_technical_only(self, title: str):
        """CJK titles SHALL NOT be detected as technical-only."""
        assert contains_only_technical_tags(title) is False

    @settings(max_examples=50)
    @given(title=strong_latin_strategy)
    def test_latin_titles_not_technical_only(self, title: str):
        """Latin titles SHALL NOT be detected as technical-only."""
        assert contains_only_technical_tags(title) is False

    def test_empty_string_is_technical_only(self):
        """Empty string SHALL be considered technical-only."""
        assert contains_only_technical_tags("") is True


# =============================================================================
# CJK Detection Tests
# =============================================================================


class TestCJKDetection:
    """Tests for CJK character detection."""

    @settings(max_examples=50)
    @given(title=strong_cjk_strategy)
    def test_detects_cjk_characters(self, title: str):
        """CJK characters SHALL be detected."""
        assert has_cjk_characters(title) is True

    @settings(max_examples=50)
    @given(title=strong_latin_strategy)
    def test_latin_not_detected_as_cjk(self, title: str):
        """Latin text SHALL NOT be detected as CJK."""
        assert has_cjk_characters(title) is False

    def test_counts_cjk_characters(self):
        """CJK character count SHALL be accurate."""
        assert count_cjk_characters("中文") == 2
        assert count_cjk_characters("中文ABC") == 2
        assert count_cjk_characters("ABC") == 0


# =============================================================================
# Hint Strength Evaluation Tests (Requirement 19.1, 19.2, 19.4)
# =============================================================================


class TestHintStrengthEvaluation:
    """Tests for hint strength evaluation."""

    @settings(max_examples=50)
    @given(title=strong_cjk_strategy)
    def test_strong_cjk_titles_are_strong(self, title: str):
        """
        **Feature: tmdb-recognition-optimization, Property 26: Fast Hint Strength Detection**
        **Validates: Requirements 19.2, 19.4**

        Strong CJK titles (>= 4 chars) SHALL be evaluated as strong.
        """
        result = evaluate_hint_strength(title)
        assert result["is_strong"] is True
        assert result["has_cjk"] is True
        assert result["cjk_count"] >= MIN_CJK_TITLE_LENGTH

    @settings(max_examples=50)
    @given(title=weak_cjk_strategy)
    def test_weak_cjk_titles_are_weak(self, title: str):
        """Weak CJK titles (< 4 chars) SHALL be evaluated as weak."""
        result = evaluate_hint_strength(title)
        assert result["is_strong"] is False
        assert result["reason"] == "short_cjk_title"

    @settings(max_examples=50)
    @given(title=strong_latin_strategy)
    def test_strong_latin_titles_are_strong(self, title: str):
        """Strong Latin titles (>= 6 chars) SHALL be evaluated as strong."""
        result = evaluate_hint_strength(title)
        assert result["is_strong"] is True
        assert result["has_cjk"] is False

    @settings(max_examples=50)
    @given(text=technical_only_strategy)
    def test_technical_only_is_weak(self, text: str):
        """Technical-only content SHALL be evaluated as weak."""
        result = evaluate_hint_strength(text)
        assert result["is_strong"] is False
        assert result["reason"] == "technical_only"

    def test_empty_string_is_weak(self):
        """Empty string SHALL be evaluated as weak."""
        result = evaluate_hint_strength("")
        assert result["is_strong"] is False
        assert result["reason"] == "empty_title"

    def test_too_many_technical_tags_is_weak(self):
        """Titles with too many technical tags SHALL be weak."""
        # Use a longer title so it's not "short_latin_title" after tag removal
        result = evaluate_hint_strength("The Amazing Movie 1080p x264 BluRay HDR DV Atmos")
        assert result["is_strong"] is False
        assert result["reason"] == "too_many_technical_tags"

    @settings(max_examples=100)
    @given(
        cjk_count=st.integers(min_value=0, max_value=20),
    )
    def test_strength_score_increases_with_cjk_count(self, cjk_count: int):
        """Strength score SHALL increase with CJK character count."""
        # Generate CJK title of specified length
        title = "中" * cjk_count if cjk_count > 0 else ""
        result = evaluate_hint_strength(title)

        if cjk_count >= MIN_CJK_TITLE_LENGTH:
            assert result["is_strong"] is True
            assert result["strength_score"] >= 0.7
        elif cjk_count > 0:
            assert result["is_strong"] is False
            assert result["strength_score"] > 0


# =============================================================================
# Fast Hint Strong Tests
# =============================================================================


class TestIsFastHintStrong:
    """Tests for is_fast_hint_strong function."""

    def test_non_dict_returns_false(self):
        """Non-dict input SHALL return False."""
        assert is_fast_hint_strong(None) is False
        assert is_fast_hint_strong("string") is False
        assert is_fast_hint_strong([]) is False

    def test_not_ok_returns_false(self):
        """Hint with ok=False SHALL return False."""
        assert is_fast_hint_strong({"ok": False}) is False

    def test_non_fallback_returns_true(self):
        """Non-fallback hint SHALL return True."""
        assert is_fast_hint_strong({"ok": True, "fallback": False}) is True

    def test_strong_cjk_fallback_returns_true(self):
        """Fallback with strong CJK title SHALL return True."""
        result = is_fast_hint_strong(
            {
                "ok": True,
                "fallback": True,
                "share_title": "肖申克的救赎",
            }
        )
        assert result is True

    def test_weak_fallback_returns_false(self):
        """Fallback with weak title SHALL return False."""
        result = is_fast_hint_strong(
            {
                "ok": True,
                "fallback": True,
                "share_title": "1080p",
            }
        )
        assert result is False

    def test_empty_title_returns_false(self):
        """Fallback with empty title SHALL return False."""
        result = is_fast_hint_strong(
            {
                "ok": True,
                "fallback": True,
                "share_title": "",
            }
        )
        assert result is False


# =============================================================================
# Evidence Level Adjustment Tests
# =============================================================================


class TestEvidenceLevelAdjustment:
    """Tests for evidence level adjustment based on hint strength."""

    def test_technical_only_caps_at_l1(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Evidence Level Cap**
        **Validates: Requirements 19.5**

        Technical-only content SHALL cap evidence level at L1.
        """
        strength_info = evaluate_hint_strength("1080p")

        for base_level in [0, 1, 2, 3]:
            adjusted = compute_evidence_level_from_hint_strength(strength_info, base_level)
            assert adjusted <= 1

    def test_short_title_caps_at_l2(self):
        """Short titles SHALL cap evidence level at L2."""
        strength_info = evaluate_hint_strength("爱")  # Short CJK

        for base_level in [0, 1, 2, 3]:
            adjusted = compute_evidence_level_from_hint_strength(strength_info, base_level)
            assert adjusted <= 2

    def test_strong_hint_preserves_level(self):
        """Strong hints SHALL preserve evidence level."""
        strength_info = evaluate_hint_strength("肖申克的救赎")

        for base_level in [0, 1, 2, 3]:
            adjusted = compute_evidence_level_from_hint_strength(strength_info, base_level)
            assert adjusted == base_level

    @settings(max_examples=100)
    @given(base_level=st.integers(min_value=0, max_value=3))
    def test_adjusted_level_never_exceeds_base(self, base_level: int):
        """Adjusted level SHALL never exceed base level."""
        # Test with various hint strengths
        for title in ["1080p", "爱", "肖申克的救赎", ""]:
            strength_info = evaluate_hint_strength(title)
            adjusted = compute_evidence_level_from_hint_strength(strength_info, base_level)
            assert adjusted <= base_level


# =============================================================================
# Summary Function Tests
# =============================================================================


class TestHintStrengthSummary:
    """Tests for hint strength summary."""

    def test_returns_complete_summary(self):
        """Summary SHALL contain all strength information."""
        result = get_hint_strength_summary("肖申克的救赎")

        assert "is_strong" in result
        assert "strength_score" in result
        assert "reason" in result
        assert "has_cjk" in result
        assert "cjk_count" in result
        assert "technical_info" in result
        assert "title" in result
        assert "recommended_action" in result

    def test_strong_hint_recommends_proceed(self):
        """Strong hint SHALL recommend proceed."""
        result = get_hint_strength_summary("肖申克的救赎")
        assert result["recommended_action"] == "proceed"

    def test_weak_hint_recommends_fetch(self):
        """Weak hint SHALL recommend fetch full evidence."""
        result = get_hint_strength_summary("1080p")
        assert result["recommended_action"] == "fetch_full_evidence"
