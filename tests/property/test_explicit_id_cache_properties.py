# -*- coding: utf-8 -*-
"""Property-based tests for explicit ID extraction and cache validation thresholds.

Tests:
- Property 18: Explicit TMDB ID Extraction (Requirement 13.1)
- Property 19: Cache Validation Thresholds (Requirement 14.1)
"""
from __future__ import annotations

import re
from typing import Optional
from unittest.mock import MagicMock

from hypothesis import given, settings, strategies as st

from application.usecases.share_resolver.pre_resolve import (
    extract_explicit_tmdb_id,
    extract_imdb_id,
)
from application.usecases.share_resolver.cache_validation import (
    validate_title_cache_hit,
    validate_series_cache_hit,
    should_disable_bad_mapping,
)
from application.usecases.share_resolver.constants import (
    TITLE_CACHE_MIN_CONFIDENCE,
    TITLE_CACHE_MIN_COVERAGE,
    CACHE_VALIDATION_MIN_SCORE,
)


# =============================================================================
# Strategies
# =============================================================================

# Valid TMDB ID range (minimum 3 digits for regex pattern)
tmdb_id_strategy = st.integers(min_value=100, max_value=9999999)

# Confidence/coverage strategies
confidence_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)
coverage_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


def create_mock_tmdb_matcher(
    extract_tmdb_id_result: Optional[int] = None,
    extract_imdb_id_result: Optional[str] = None,
) -> MagicMock:
    """Create a mock TMDB matcher for testing."""
    mock = MagicMock()
    mock.extract_tmdb_id_from_text.return_value = extract_tmdb_id_result
    mock.extract_imdb_id_from_text.return_value = extract_imdb_id_result
    return mock


# =============================================================================
# Property 18: Explicit TMDB ID Extraction (Requirement 13.1)
# =============================================================================

class TestExplicitTmdbIdExtraction:
    """
    **Feature: share-resolver-optimization, Property 18: Explicit TMDB ID Extraction**
    **Validates: Requirements 13.1**
    
    For any text containing explicit TMDB ID patterns (tmdb:123, tmdbid-123, {tmdbid-123}),
    the extractor SHALL return the correct ID.
    """
    
    @settings(max_examples=20)
    @given(tmdb_id=tmdb_id_strategy)
    def test_tmdb_colon_pattern(self, tmdb_id: int):
        """
        **Feature: share-resolver-optimization, Property 18: Explicit TMDB ID Extraction**
        **Validates: Requirements 13.1**
        
        Extracts TMDB ID from tmdb:123 pattern.
        """
        sources = [f"Movie.Name.tmdb:{tmdb_id}.mkv"]
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        mock_matcher = create_mock_tmdb_matcher()
        
        result_id, is_explicit = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        
        assert result_id == tmdb_id
        assert is_explicit is True
    
    @settings(max_examples=20)
    @given(tmdb_id=tmdb_id_strategy)
    def test_tmdb_dash_pattern(self, tmdb_id: int):
        """
        **Feature: share-resolver-optimization, Property 18: Explicit TMDB ID Extraction**
        **Validates: Requirements 13.1**
        
        Extracts TMDB ID from tmdb-123 pattern.
        """
        sources = [f"Movie.Name.tmdb-{tmdb_id}.mkv"]
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        mock_matcher = create_mock_tmdb_matcher()
        
        result_id, is_explicit = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        
        assert result_id == tmdb_id
        assert is_explicit is True
    
    @settings(max_examples=20)
    @given(tmdb_id=tmdb_id_strategy)
    def test_tmdbid_brace_pattern(self, tmdb_id: int):
        """
        **Feature: share-resolver-optimization, Property 18: Explicit TMDB ID Extraction**
        **Validates: Requirements 13.1**
        
        Extracts TMDB ID from {tmdbid-123} pattern.
        """
        sources = [f"Movie.Name.{{tmdbid-{tmdb_id}}}.mkv"]
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        mock_matcher = create_mock_tmdb_matcher()
        
        result_id, is_explicit = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        
        assert result_id == tmdb_id
        assert is_explicit is True
    
    @settings(max_examples=20)
    @given(tmdb_id=tmdb_id_strategy)
    def test_case_insensitive(self, tmdb_id: int):
        """
        **Feature: share-resolver-optimization, Property 18: Explicit TMDB ID Extraction**
        **Validates: Requirements 13.1**
        
        Pattern matching SHALL be case-insensitive.
        """
        sources = [f"Movie.Name.TMDB:{tmdb_id}.mkv"]
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        mock_matcher = create_mock_tmdb_matcher()
        
        result_id, is_explicit = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        
        assert result_id == tmdb_id
        assert is_explicit is True
    
    @settings(max_examples=20)
    @given(tmdb_id=tmdb_id_strategy)
    def test_fallback_to_relaxed(self, tmdb_id: int):
        """
        **Feature: share-resolver-optimization, Property 18: Explicit TMDB ID Extraction**
        **Validates: Requirements 13.1**
        
        Falls back to relaxed extraction when explicit pattern not found.
        """
        sources = ["Movie.Name.mkv"]
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        mock_matcher = create_mock_tmdb_matcher(extract_tmdb_id_result=tmdb_id)
        
        result_id, is_explicit = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        
        assert result_id == tmdb_id
        assert is_explicit is False  # Not from explicit pattern
    
    def test_no_id_returns_none(self):
        """
        **Feature: share-resolver-optimization, Property 18: Explicit TMDB ID Extraction**
        **Validates: Requirements 13.1**
        
        Returns None when no TMDB ID found.
        """
        sources = ["Movie.Name.mkv", "other_file.mkv"]
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        mock_matcher = create_mock_tmdb_matcher(extract_tmdb_id_result=None)
        
        result_id, is_explicit = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        
        assert result_id is None
        assert is_explicit is False
    
    @settings(max_examples=20)
    @given(
        imdb_id=st.from_regex(r"tt\d{7,8}", fullmatch=True),
    )
    def test_imdb_id_extraction(self, imdb_id: str):
        """
        **Feature: share-resolver-optimization, Property 18b: IMDb ID Extraction**
        **Validates: Requirements 13.2**
        
        Extracts IMDb ID from sources.
        """
        sources = [f"Movie.Name.{imdb_id}.mkv"]
        mock_matcher = create_mock_tmdb_matcher(extract_imdb_id_result=imdb_id)
        
        result = extract_imdb_id(sources, mock_matcher)
        
        assert result == imdb_id


# =============================================================================
# Property 19: Cache Validation Thresholds (Requirement 14.1)
# =============================================================================

class TestCacheValidationThresholds:
    """
    **Feature: share-resolver-optimization, Property 19: Cache Validation Thresholds**
    **Validates: Requirements 14.1**
    
    For any title cache hit with confidence < 0.82 or coverage < 0.60,
    the validation SHALL fail and return rejection reason.
    """
    
    @settings(max_examples=20)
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
    def test_valid_above_thresholds(self, confidence: float, coverage: float):
        """
        **Feature: share-resolver-optimization, Property 19: Cache Validation Thresholds**
        **Validates: Requirements 14.1**
        
        Title cache hit is valid when confidence >= 0.82 AND coverage >= 0.60.
        """
        is_valid, reason = validate_title_cache_hit(confidence, coverage)
        
        assert is_valid, f"Should be valid with confidence={confidence}, coverage={coverage}"
        assert reason is None
    
    @settings(max_examples=20)
    @given(
        confidence=st.floats(
            min_value=0.0,
            max_value=TITLE_CACHE_MIN_CONFIDENCE - 0.01,
            allow_nan=False,
        ),
        coverage=coverage_strategy,
    )
    def test_invalid_low_confidence(self, confidence: float, coverage: float):
        """
        **Feature: share-resolver-optimization, Property 19: Cache Validation Thresholds**
        **Validates: Requirements 14.1**
        
        Title cache is invalid when confidence < 0.82.
        """
        is_valid, reason = validate_title_cache_hit(confidence, coverage)
        
        assert not is_valid
        assert "confidence_too_low" in (reason or "")
    
    @settings(max_examples=20)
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
    def test_invalid_low_coverage(self, confidence: float, coverage: float):
        """
        **Feature: share-resolver-optimization, Property 19: Cache Validation Thresholds**
        **Validates: Requirements 14.1**
        
        Title cache is invalid when coverage < 0.60.
        """
        is_valid, reason = validate_title_cache_hit(confidence, coverage)
        
        assert not is_valid
        assert "coverage_too_low" in (reason or "")
    
    @settings(max_examples=20)
    @given(
        score=st.floats(
            min_value=0.0,
            max_value=CACHE_VALIDATION_MIN_SCORE - 0.01,
            allow_nan=False,
        ),
    )
    def test_bad_mapping_disabled(self, score: float):
        """
        **Feature: share-resolver-optimization, Property 19: Cache Validation Thresholds**
        **Validates: Requirements 14.3**
        
        When validation fails with score < 0.72, the bad mapping SHALL be disabled.
        """
        should_disable = should_disable_bad_mapping(score)
        
        assert should_disable, f"Should disable mapping with score={score}"
    
    @settings(max_examples=20)
    @given(
        score=st.floats(
            min_value=CACHE_VALIDATION_MIN_SCORE,
            max_value=1.0,
            allow_nan=False,
        ),
    )
    def test_good_mapping_not_disabled(self, score: float):
        """
        **Feature: share-resolver-optimization, Property 19: Cache Validation Thresholds**
        **Validates: Requirements 14.3**
        
        Mapping should NOT be disabled when score >= 0.72.
        """
        should_disable = should_disable_bad_mapping(score)
        
        assert not should_disable, f"Should not disable mapping with score={score}"
    
    def test_threshold_constants_from_config(self):
        """
        **Feature: share-resolver-optimization, Property 19: Cache Validation Thresholds**
        **Validates: Requirements 14.4**
        
        Validation thresholds SHALL be configurable via constants.py.
        """
        # Verify constants are defined and have expected values
        assert TITLE_CACHE_MIN_CONFIDENCE == 0.82
        assert TITLE_CACHE_MIN_COVERAGE == 0.60
        assert CACHE_VALIDATION_MIN_SCORE == 0.72
