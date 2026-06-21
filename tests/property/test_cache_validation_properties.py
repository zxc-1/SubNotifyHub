"""Property-based tests for cache validation module.

Tests:
- Property 9: Cache Validation Threshold (Requirement 8.3)
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from application.usecases.share_resolver.cache_validation import (
    check_media_type_consistency,
    compute_cache_seed_score,
    should_disable_bad_mapping,
    validate_cache_hit,
    validate_series_cache_hit,
    validate_title_cache_hit,
)
from application.usecases.share_resolver.constants import (
    CACHE_VALIDATION_MIN_SCORE,
    SERIES_CACHE_MAX_YEAR_DIFF,
    SERIES_CACHE_MIN_CONFIDENCE,
    TITLE_CACHE_MIN_CONFIDENCE,
    TITLE_CACHE_MIN_COVERAGE,
)

# =============================================================================
# Strategies
# =============================================================================

confidence_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)

coverage_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)

year_strategy = st.integers(min_value=1990, max_value=2030)

media_type_strategy = st.sampled_from(["tv", "movie", None])


# =============================================================================
# Property 9: Cache Validation Threshold (Requirement 8.3)
# =============================================================================


class TestCacheValidationThreshold:
    """Property 9: Cache validation threshold checks."""

    @settings(max_examples=100)
    @given(
        confidence=st.floats(
            min_value=TITLE_CACHE_MIN_CONFIDENCE,
            max_value=1.0,
            allow_nan=False,
        ),
        coverage=st.floats(
            min_value=TITLE_CACHE_MIN_COVERAGE,
            max_value=1.0,
            allow_nan=False,
        ),
    )
    def test_title_cache_valid_above_threshold(self, confidence: float, coverage: float):
        """
        **Feature: tmdb-recognition-optimization, Property 9: Cache Validation Threshold**
        **Validates: Requirements 8.1, 8.3**

        Title cache hit is valid when confidence >= 0.82 AND coverage >= 0.60.
        """
        is_valid, reason = validate_title_cache_hit(confidence, coverage)

        assert is_valid, f"Should be valid with confidence={confidence}, coverage={coverage}"
        assert reason is None

    @settings(max_examples=100)
    @given(
        confidence=st.floats(
            min_value=0.0,
            max_value=TITLE_CACHE_MIN_CONFIDENCE - 0.01,
            allow_nan=False,
        ),
        coverage=coverage_strategy,
    )
    def test_title_cache_invalid_low_confidence(self, confidence: float, coverage: float):
        """Title cache is invalid when confidence is too low."""
        is_valid, reason = validate_title_cache_hit(confidence, coverage)

        assert not is_valid
        assert "confidence_too_low" in (reason or "")

    @settings(max_examples=100)
    @given(
        confidence=st.floats(
            min_value=TITLE_CACHE_MIN_CONFIDENCE,
            max_value=1.0,
            allow_nan=False,
        ),
        coverage=st.floats(
            min_value=0.0,
            max_value=TITLE_CACHE_MIN_COVERAGE - 0.01,
            allow_nan=False,
        ),
    )
    def test_title_cache_invalid_low_coverage(self, confidence: float, coverage: float):
        """Title cache is invalid when coverage is too low."""
        is_valid, reason = validate_title_cache_hit(confidence, coverage)

        assert not is_valid
        assert "coverage_too_low" in (reason or "")

    @settings(max_examples=100)
    @given(
        confidence=st.floats(
            min_value=SERIES_CACHE_MIN_CONFIDENCE,
            max_value=1.0,
            allow_nan=False,
        ),
        query_year=year_strategy,
        year_diff=st.integers(min_value=0, max_value=SERIES_CACHE_MAX_YEAR_DIFF),
    )
    def test_series_cache_valid_year_match(self, confidence: float, query_year: int, year_diff: int):
        """
        **Feature: tmdb-recognition-optimization, Property 9b: Series Cache Year Match**
        **Validates: Requirements 8.2**

        Series cache hit is valid when year matches within 2 years.
        """
        cached_year = query_year + year_diff

        is_valid, reason = validate_series_cache_hit(confidence, query_year, cached_year)

        assert is_valid, f"Should be valid with year_diff={year_diff}"
        assert reason is None

    @settings(max_examples=100)
    @given(
        confidence=st.floats(
            min_value=SERIES_CACHE_MIN_CONFIDENCE,
            max_value=1.0,
            allow_nan=False,
        ),
        query_year=year_strategy,
        year_diff=st.integers(min_value=SERIES_CACHE_MAX_YEAR_DIFF + 1, max_value=10),
    )
    def test_series_cache_invalid_year_mismatch(self, confidence: float, query_year: int, year_diff: int):
        """Series cache is invalid when year difference exceeds threshold."""
        cached_year = query_year + year_diff

        is_valid, reason = validate_series_cache_hit(confidence, query_year, cached_year)

        assert not is_valid
        assert "year_mismatch" in (reason or "")

    def test_title_cache_invalid_cached_year_rejects_without_raising(self):
        """Invalid cached year SHALL reject the cache hit without raising."""
        is_valid, reason = validate_title_cache_hit(
            confidence=TITLE_CACHE_MIN_CONFIDENCE,
            coverage=TITLE_CACHE_MIN_COVERAGE,
            query_year=2024,
            cached_year="not-a-year",
        )

        assert not is_valid
        assert "year_invalid" in (reason or "")

    def test_validate_cache_hit_rejects_unknown_cache_type(self):
        """Unknown cache types SHALL not pass validation by only running media-type checks."""
        result = validate_cache_hit(
            cache_type="unknown",
            confidence=1.0,
            coverage=1.0,
            evidence_media_type="movie",
            cached_media_type="movie",
        )

        assert result["is_valid"] is False
        assert result["rejection_reason"] == "unknown_cache_type:unknown"


# =============================================================================
# Bad Mapping Disable Tests
# =============================================================================


class TestBadMappingDisable:
    """Tests for bad mapping disable logic."""

    @settings(max_examples=100)
    @given(
        score=st.floats(
            min_value=0.0,
            max_value=CACHE_VALIDATION_MIN_SCORE - 0.01,
            allow_nan=False,
        ),
    )
    def test_should_disable_low_score(self, score: float):
        """
        **Feature: tmdb-recognition-optimization, Property 9c: Bad Mapping Disable**
        **Validates: Requirements 8.3**

        When validation score < 0.72, mapping should be disabled.
        """
        should_disable = should_disable_bad_mapping(score)

        assert should_disable, f"Should disable mapping with score={score}"

    @settings(max_examples=100)
    @given(
        score=st.floats(
            min_value=CACHE_VALIDATION_MIN_SCORE,
            max_value=1.0,
            allow_nan=False,
        ),
    )
    def test_should_not_disable_high_score(self, score: float):
        """Mapping should not be disabled when score is high enough."""
        should_disable = should_disable_bad_mapping(score)

        assert not should_disable, f"Should not disable mapping with score={score}"


# =============================================================================
# Media Type Consistency Tests
# =============================================================================


class TestMediaTypeConsistency:
    """Tests for media type consistency checks."""

    @settings(max_examples=100)
    @given(
        evidence_mt=st.sampled_from(["tv", "movie"]),
    )
    def test_strong_tv_rejects_movie(self, evidence_mt: str):
        """
        **Feature: tmdb-recognition-optimization, Property 9d: Media Type Consistency**
        **Validates: Requirements 8.5**

        Strong TV evidence should reject movie mapping.
        """
        is_consistent, reason = check_media_type_consistency(
            evidence_media_type=evidence_mt,
            cached_media_type="movie",
            strong_tv_evidence=True,
        )

        assert not is_consistent
        assert "strong_tv_evidence_rejects_movie" in (reason or "")

    @settings(max_examples=100)
    @given(
        cached_mt=st.sampled_from(["tv", "movie"]),
    )
    def test_strong_tv_accepts_tv(self, cached_mt: str):
        """Strong TV evidence accepts TV mapping."""
        if cached_mt == "movie":
            return  # Skip - covered by other test

        is_consistent, reason = check_media_type_consistency(
            evidence_media_type="tv",
            cached_media_type=cached_mt,
            strong_tv_evidence=True,
        )

        assert is_consistent
        assert reason is None

    @settings(max_examples=100)
    @given(
        evidence_mt=st.sampled_from(["tv", "movie"]),
        cached_mt=st.sampled_from(["tv", "movie"]),
    )
    def test_media_type_mismatch_detected(self, evidence_mt: str, cached_mt: str):
        """Media type mismatch is detected."""
        is_consistent, reason = check_media_type_consistency(
            evidence_media_type=evidence_mt,
            cached_media_type=cached_mt,
            strong_tv_evidence=False,
        )

        if evidence_mt != cached_mt:
            assert not is_consistent
            assert "media_type_mismatch" in (reason or "")
        else:
            assert is_consistent


# =============================================================================
# Comprehensive Validation Tests
# =============================================================================


class TestComprehensiveValidation:
    """Tests for comprehensive cache validation."""

    @settings(max_examples=100)
    @given(
        confidence=st.floats(
            min_value=TITLE_CACHE_MIN_CONFIDENCE,
            max_value=1.0,
            allow_nan=False,
        ),
        coverage=st.floats(
            min_value=TITLE_CACHE_MIN_COVERAGE,
            max_value=1.0,
            allow_nan=False,
        ),
    )
    def test_valid_title_cache_comprehensive(self, confidence: float, coverage: float):
        """Comprehensive validation passes for valid title cache."""
        result = validate_cache_hit(
            cache_type="title",
            confidence=confidence,
            coverage=coverage,
        )

        assert result["is_valid"]
        assert result["rejection_reason"] is None

    @settings(max_examples=100)
    @given(
        confidence=st.floats(
            min_value=0.0,
            max_value=CACHE_VALIDATION_MIN_SCORE - 0.01,
            allow_nan=False,
        ),
        coverage=coverage_strategy,
    )
    def test_invalid_cache_should_disable(self, confidence: float, coverage: float):
        """Invalid cache with low score should be marked for disable."""
        result = validate_cache_hit(
            cache_type="title",
            confidence=confidence,
            coverage=coverage,
        )

        assert not result["is_valid"]
        assert result["should_disable"]


# =============================================================================
# Seed Score Tests
# =============================================================================


class TestSeedScore:
    """Tests for cache seed score computation."""

    @settings(max_examples=100)
    @given(
        base_score=confidence_strategy,
    )
    def test_seed_score_with_title(self, base_score: float):
        """Seed score equals base score when title is available."""
        score = compute_cache_seed_score(base_score, is_explicit_id=False, has_query_title=True)

        assert abs(score - base_score) < 1e-9

    @settings(max_examples=100)
    @given(
        base_score=confidence_strategy,
    )
    def test_seed_score_explicit_no_title(self, base_score: float):
        """Explicit ID without title gets 0.95 score."""
        score = compute_cache_seed_score(base_score, is_explicit_id=True, has_query_title=False)

        assert abs(score - 0.95) < 1e-9

    @settings(max_examples=100)
    @given(
        base_score=confidence_strategy,
    )
    def test_seed_score_implicit_no_title(self, base_score: float):
        """Implicit ID without title gets 0.85 score."""
        score = compute_cache_seed_score(base_score, is_explicit_id=False, has_query_title=False)

        assert abs(score - 0.85) < 1e-9
