"""Property-based tests for sequel detection module.

Tests:
- Sequel marker detection (Requirement 18.1, 18.3)
- Sequel number normalization (Requirement 18.5)
- Sequel mismatch penalty (Requirement 18.2, 18.4)
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from application.usecases.share_resolver.sequel_detection import (
    SEQUEL_MISMATCH_PENALTY,
    SEQUEL_NUMBER_MISMATCH_PENALTY,
    apply_sequel_penalty_to_score,
    are_same_franchise,
    compute_sequel_mismatch_penalty,
    detect_sequel_markers,
    extract_base_title,
    get_sequel_comparison_summary,
    get_sequel_number,
    has_sequel_marker,
    normalize_sequel_number,
)

# =============================================================================
# Strategies
# =============================================================================

# Arabic numeral sequel titles
arabic_sequel_strategy = st.sampled_from(
    [
        ("Avengers 2", 2),
        ("Iron Man 3", 3),
        ("Fast & Furious 7", 7),
        ("Toy Story 4", 4),
        ("复仇者联盟 2", 2),
    ]
)

# Roman numeral sequel titles
roman_sequel_strategy = st.sampled_from(
    [
        ("Rocky II", 2),
        ("Rocky III", 3),
        ("Rocky IV", 4),
        ("Star Wars Episode V", 5),
        ("Final Fantasy VII", 7),
    ]
)

# Chinese sequel titles
chinese_sequel_strategy = st.sampled_from(
    [
        ("复仇者联盟 第二部", 2),
        ("复仇者联盟 第三部", 3),
        ("功夫熊猫 续集", 2),
        ("星球大战 前传", 0),
    ]
)

# Part pattern sequel titles
part_sequel_strategy = st.sampled_from(
    [
        ("Dune Part 2", 2),
        ("Harry Potter Part II", 2),
        ("Mission Impossible: Part 3", 3),
    ]
)

# Non-sequel titles
non_sequel_strategy = st.sampled_from(
    [
        "The Shawshank Redemption",
        "Inception",
        "Interstellar",
        "肖申克的救赎",
        "盗梦空间",
    ]
)

# Score strategy
score_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


# =============================================================================
# Sequel Number Normalization Tests (Requirement 18.5)
# =============================================================================


class TestSequelNumberNormalization:
    """Tests for sequel number normalization."""

    @settings(max_examples=100)
    @given(num=st.integers(min_value=1, max_value=15))
    def test_normalizes_arabic_numerals(self, num: int):
        """
        **Feature: tmdb-recognition-optimization, Property 25: Sequel Number Mismatch Penalty**
        **Validates: Requirements 18.5**

        Arabic numerals SHALL be normalized to integers.
        """
        result = normalize_sequel_number(str(num))
        assert result == num

    def test_normalizes_roman_numerals(self):
        """Roman numerals SHALL be normalized to integers."""
        test_cases = [
            ("I", 1),
            ("II", 2),
            ("III", 3),
            ("IV", 4),
            ("V", 5),
            ("VI", 6),
            ("VII", 7),
            ("VIII", 8),
            ("IX", 9),
            ("X", 10),
        ]
        for roman, expected in test_cases:
            result = normalize_sequel_number(roman)
            assert result == expected, f"Failed for {roman}"

    def test_normalizes_chinese_numbers(self):
        """Chinese numbers SHALL be normalized to integers."""
        test_cases = [
            ("一", 1),
            ("二", 2),
            ("三", 3),
            ("四", 4),
            ("五", 5),
            ("六", 6),
            ("七", 7),
            ("八", 8),
            ("九", 9),
            ("十", 10),
        ]
        for cn, expected in test_cases:
            result = normalize_sequel_number(cn)
            assert result == expected, f"Failed for {cn}"

    def test_empty_string_returns_none(self):
        """Empty string SHALL return None."""
        assert normalize_sequel_number("") is None
        assert normalize_sequel_number(None) is None

    def test_invalid_string_returns_none(self):
        """Invalid strings SHALL return None."""
        assert normalize_sequel_number("abc") is None
        assert normalize_sequel_number("xyz") is None


# =============================================================================
# Sequel Marker Detection Tests (Requirement 18.1, 18.3)
# =============================================================================


class TestSequelMarkerDetection:
    """Tests for sequel marker detection."""

    @settings(max_examples=50)
    @given(data=arabic_sequel_strategy)
    def test_detects_arabic_numeral_sequels(self, data):
        """
        **Feature: tmdb-recognition-optimization, Property 24: Sequel Marker Consistency**
        **Validates: Requirements 18.1, 18.3**

        Arabic numeral sequels SHALL be detected.
        """
        title, expected_num = data
        result = detect_sequel_markers(title)

        assert result["has_sequel_marker"] is True
        assert result["sequel_number"] == expected_num

    @settings(max_examples=50)
    @given(data=roman_sequel_strategy)
    def test_detects_roman_numeral_sequels(self, data):
        """Roman numeral sequels SHALL be detected."""
        title, expected_num = data
        result = detect_sequel_markers(title)

        assert result["has_sequel_marker"] is True
        assert result["sequel_number"] == expected_num

    @settings(max_examples=50)
    @given(data=chinese_sequel_strategy)
    def test_detects_chinese_sequels(self, data):
        """Chinese sequel markers SHALL be detected."""
        title, expected_num = data
        result = detect_sequel_markers(title)

        assert result["has_sequel_marker"] is True
        assert result["sequel_number"] == expected_num

    @settings(max_examples=50)
    @given(data=part_sequel_strategy)
    def test_detects_part_patterns(self, data):
        """Part pattern sequels SHALL be detected."""
        title, expected_num = data
        result = detect_sequel_markers(title)

        assert result["has_sequel_marker"] is True
        assert result["sequel_number"] == expected_num

    @settings(max_examples=50)
    @given(title=non_sequel_strategy)
    def test_non_sequels_not_detected(self, title: str):
        """Non-sequel titles SHALL NOT be detected as sequels."""
        result = detect_sequel_markers(title)
        assert result["has_sequel_marker"] is False

    def test_empty_string_not_sequel(self):
        """Empty string SHALL NOT be detected as sequel."""
        result = detect_sequel_markers("")
        assert result["has_sequel_marker"] is False

        result = detect_sequel_markers(None)
        assert result["has_sequel_marker"] is False


class TestHasSequelMarker:
    """Tests for has_sequel_marker helper."""

    def test_returns_true_for_sequels(self):
        """Sequel titles SHALL return True."""
        assert has_sequel_marker("Avengers 2") is True
        assert has_sequel_marker("Rocky II") is True
        assert has_sequel_marker("复仇者联盟 第二部") is True

    def test_returns_false_for_non_sequels(self):
        """Non-sequel titles SHALL return False."""
        assert has_sequel_marker("Inception") is False
        assert has_sequel_marker("盗梦空间") is False


class TestGetSequelNumber:
    """Tests for get_sequel_number helper."""

    def test_returns_number_for_sequels(self):
        """Sequel titles SHALL return sequel number."""
        assert get_sequel_number("Avengers 2") == 2
        assert get_sequel_number("Rocky III") == 3
        assert get_sequel_number("复仇者联盟 第二部") == 2

    def test_returns_none_for_non_sequels(self):
        """Non-sequel titles SHALL return None."""
        assert get_sequel_number("Inception") is None
        assert get_sequel_number("盗梦空间") is None


# =============================================================================
# Sequel Mismatch Penalty Tests (Requirement 18.2, 18.4)
# =============================================================================


class TestSequelMismatchPenalty:
    """Tests for sequel mismatch penalty."""

    def test_penalty_when_candidate_has_sequel_query_not(self):
        """
        **Feature: tmdb-recognition-optimization, Property 24: Sequel Marker Consistency**
        **Validates: Requirements 18.2**

        Penalty SHALL be applied when candidate has sequel but query doesn't.
        """
        penalty, info = compute_sequel_mismatch_penalty(
            query_title="Avengers",
            candidate_title="Avengers 2",
        )

        assert penalty == SEQUEL_MISMATCH_PENALTY
        assert info["penalty_reason"] == "candidate_has_sequel_query_not"

    def test_penalty_when_query_has_sequel_candidate_not(self):
        """Penalty SHALL be applied when query has sequel but candidate doesn't."""
        penalty, info = compute_sequel_mismatch_penalty(
            query_title="Avengers 2",
            candidate_title="Avengers",
        )

        assert penalty == SEQUEL_MISMATCH_PENALTY
        assert info["penalty_reason"] == "query_has_sequel_candidate_not"

    def test_larger_penalty_for_number_mismatch(self):
        """
        **Feature: tmdb-recognition-optimization, Property 25: Sequel Number Mismatch Penalty**
        **Validates: Requirements 18.4**

        Larger penalty SHALL be applied when sequel numbers differ.
        """
        penalty, info = compute_sequel_mismatch_penalty(
            query_title="Avengers 2",
            candidate_title="Avengers 3",
        )

        assert penalty == SEQUEL_NUMBER_MISMATCH_PENALTY
        assert info["penalty_reason"] == "sequel_number_mismatch"

    def test_no_penalty_when_both_match(self):
        """No penalty SHALL be applied when sequel markers match."""
        penalty, info = compute_sequel_mismatch_penalty(
            query_title="Avengers 2",
            candidate_title="Avengers 2",
        )

        assert penalty == 0.0
        assert info["penalty_reason"] is None

    def test_no_penalty_when_neither_has_sequel(self):
        """No penalty SHALL be applied when neither has sequel marker."""
        penalty, info = compute_sequel_mismatch_penalty(
            query_title="Inception",
            candidate_title="Interstellar",
        )

        assert penalty == 0.0
        assert info["penalty_reason"] is None

    @settings(max_examples=100)
    @given(
        query_num=st.integers(min_value=2, max_value=10),
        candidate_num=st.integers(min_value=2, max_value=10),
    )
    def test_number_mismatch_penalty_consistency(self, query_num: int, candidate_num: int):
        """Sequel number mismatch penalty SHALL be consistent."""
        penalty, info = compute_sequel_mismatch_penalty(
            query_title=f"Movie {query_num}",
            candidate_title=f"Movie {candidate_num}",
        )

        if query_num == candidate_num:
            assert penalty == 0.0
        else:
            assert penalty == SEQUEL_NUMBER_MISMATCH_PENALTY


class TestApplySequelPenaltyToScore:
    """Tests for applying sequel penalty to score."""

    @settings(max_examples=100)
    @given(score=score_strategy)
    def test_penalty_reduces_score(self, score: float):
        """Penalty SHALL reduce score."""
        adjusted, info = apply_sequel_penalty_to_score(
            score=score,
            query_title="Avengers",
            candidate_title="Avengers 2",
        )

        assert adjusted < score
        assert info["original_score"] == score
        assert info["adjusted_score"] == adjusted

    @settings(max_examples=100)
    @given(score=score_strategy)
    def test_no_penalty_preserves_score(self, score: float):
        """No penalty SHALL preserve score."""
        adjusted, info = apply_sequel_penalty_to_score(
            score=score,
            query_title="Inception",
            candidate_title="Interstellar",
        )

        assert adjusted == score


# =============================================================================
# Base Title Extraction Tests
# =============================================================================


class TestBaseTitleExtraction:
    """Tests for base title extraction."""

    def test_removes_arabic_numeral(self):
        """Arabic numeral SHALL be removed."""
        result = extract_base_title("Avengers 2")
        assert "2" not in result
        assert "Avengers" in result

    def test_removes_roman_numeral(self):
        """Roman numeral SHALL be removed."""
        result = extract_base_title("Rocky II")
        assert "II" not in result
        assert "Rocky" in result

    def test_removes_chinese_sequel_marker(self):
        """Chinese sequel marker SHALL be removed."""
        result = extract_base_title("复仇者联盟 第二部")
        assert "第二部" not in result
        assert "复仇者联盟" in result

    def test_preserves_non_sequel_title(self):
        """Non-sequel title SHALL be preserved."""
        result = extract_base_title("Inception")
        assert result == "Inception"


# =============================================================================
# Franchise Detection Tests
# =============================================================================


class TestFranchiseDetection:
    """Tests for franchise detection."""

    def test_same_franchise_different_sequels(self):
        """Different sequels of same franchise SHALL be detected."""
        assert are_same_franchise("Avengers 2", "Avengers 3") is True
        assert are_same_franchise("Rocky II", "Rocky IV") is True

    def test_different_franchises(self):
        """Different franchises SHALL NOT be detected as same."""
        assert are_same_franchise("Avengers", "Inception") is False
        assert are_same_franchise("Rocky", "Rambo") is False

    def test_empty_strings(self):
        """Empty strings SHALL return False."""
        assert are_same_franchise("", "Avengers") is False
        assert are_same_franchise("Avengers", "") is False


# =============================================================================
# Summary Function Tests
# =============================================================================


class TestSequelComparisonSummary:
    """Tests for sequel comparison summary."""

    def test_returns_complete_summary(self):
        """Summary SHALL contain all comparison information."""
        result = get_sequel_comparison_summary(
            query_title="Avengers 2",
            candidate_title="Avengers 3",
        )

        assert "query" in result
        assert "candidate" in result
        assert "same_franchise" in result
        assert "penalty" in result
        assert "penalty_info" in result

        assert result["query"]["has_sequel_marker"] is True
        assert result["candidate"]["has_sequel_marker"] is True
        assert result["same_franchise"] is True
        assert result["penalty"] == SEQUEL_NUMBER_MISMATCH_PENALTY

    def test_summary_for_non_sequels(self):
        """Summary SHALL work for non-sequel titles."""
        result = get_sequel_comparison_summary(
            query_title="Inception",
            candidate_title="Interstellar",
        )

        assert result["query"]["has_sequel_marker"] is False
        assert result["candidate"]["has_sequel_marker"] is False
        assert result["penalty"] == 0.0
