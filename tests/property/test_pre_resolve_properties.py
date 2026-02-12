"""Property-based tests for pre_resolve module.

Tests:
- Property 1: Pre-resolve Determinism (Requirements 1.2, 1.8)
- Property 2: Pre-resolve Early Return (Requirement 1.7)
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import MagicMock, AsyncMock

import pytest
from hypothesis import given, strategies as st, settings, assume

from application.usecases.share_resolver.pre_resolve import (
    extract_explicit_tmdb_id,
    extract_imdb_id,
    determine_media_type_preference,
    _derive_title_year_from_evidence_without_tmdbid,
)


# =============================================================================
# Strategies
# =============================================================================

# Valid TMDB ID range (minimum 3 digits for regex pattern)
tmdb_id_strategy = st.integers(min_value=100, max_value=9999999)

# Year strategy
year_strategy = st.integers(min_value=1990, max_value=2030)

# Title strategy - non-empty strings with reasonable characters
title_strategy = st.text(
    alphabet=st.characters(
        whitelist_categories=("L", "N", "P", "Z"),
        whitelist_characters=" -_()[]",
    ),
    min_size=1,
    max_size=100,
).filter(lambda x: x.strip())

# CJK title strategy
cjk_title_strategy = st.text(
    alphabet=st.characters(
        whitelist_categories=("Lo",),  # CJK characters
    ),
    min_size=2,
    max_size=20,
).filter(lambda x: x.strip())

# Filename strategy
filename_strategy = st.text(
    alphabet=st.characters(
        whitelist_categories=("L", "N"),
        whitelist_characters=" -_.()[]",
    ),
    min_size=1,
    max_size=100,
).filter(lambda x: x.strip())

# Media type strategy
media_type_strategy = st.sampled_from(["tv", "movie"])

# Season hint strategy
season_hint_strategy = st.one_of(
    st.none(),
    st.integers(min_value=1, max_value=20),
)

# Video count strategy
video_count_strategy = st.integers(min_value=0, max_value=100)


# =============================================================================
# Mock TMDB Matcher
# =============================================================================

def create_mock_tmdb_matcher(
    detect_tv_hint_result: bool = False,
    extract_tmdb_id_result: Optional[int] = None,
    extract_imdb_id_result: Optional[str] = None,
    parse_title_year_result: Tuple[str, Optional[int], Optional[str]] = ("", None, None),
) -> MagicMock:
    """Create a mock TMDB matcher for testing."""
    mock = MagicMock()
    mock.detect_tv_hint.return_value = detect_tv_hint_result
    mock.extract_tmdb_id_from_text.return_value = extract_tmdb_id_result
    mock.extract_imdb_id_from_text.return_value = extract_imdb_id_result
    mock.parse_title_year_from_filename.return_value = parse_title_year_result
    return mock


# =============================================================================
# Property 1: Pre-resolve Determinism (Requirements 1.2, 1.8)
# =============================================================================

class TestPreResolveDeterminism:
    """
    **Feature: tmdb-lookup-refactor, Property 1: Pre-resolve Determinism**
    **Validates: Requirements 1.2, 1.8**
    
    For any set of input parameters, the pre-resolve functions SHALL produce
    deterministic results - the same inputs always produce the same outputs.
    """
    
    @settings(max_examples=100)
    @given(
        tmdb_id=tmdb_id_strategy,
        source_count=st.integers(min_value=1, max_value=5),
    )
    def test_extract_explicit_tmdb_id_determinism(self, tmdb_id: int, source_count: int):
        """
        **Feature: tmdb-lookup-refactor, Property 1: Pre-resolve Determinism**
        **Validates: Requirements 1.2, 1.8**
        
        extract_explicit_tmdb_id() produces deterministic results for same inputs.
        """
        # Create sources with explicit TMDB ID pattern
        sources = [f"Movie.Name.tmdb-{tmdb_id}.mkv"] + ["other_file.mkv"] * (source_count - 1)
        
        # Create regex pattern
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        
        # Create mock matcher
        mock_matcher = create_mock_tmdb_matcher()
        
        # Call twice with same inputs
        result1 = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        result2 = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        
        # Results should be identical
        assert result1 == result2, "Same inputs should produce same outputs"
    
    @settings(max_examples=100)
    @given(
        imdb_id=st.from_regex(r"tt\d{7,8}", fullmatch=True),
        source_count=st.integers(min_value=1, max_value=5),
    )
    def test_extract_imdb_id_determinism(self, imdb_id: str, source_count: int):
        """
        **Feature: tmdb-lookup-refactor, Property 1: Pre-resolve Determinism**
        **Validates: Requirements 1.2, 1.8**
        
        extract_imdb_id() produces deterministic results for same inputs.
        """
        sources = [f"Movie.Name.{imdb_id}.mkv"] + ["other_file.mkv"] * (source_count - 1)
        
        # Create mock matcher that returns the IMDb ID
        mock_matcher = create_mock_tmdb_matcher(extract_imdb_id_result=imdb_id)
        
        # Call twice with same inputs
        result1 = extract_imdb_id(sources, mock_matcher)
        result2 = extract_imdb_id(sources, mock_matcher)
        
        # Results should be identical
        assert result1 == result2, "Same inputs should produce same outputs"
    
    @settings(max_examples=100)
    @given(
        season_hint=season_hint_strategy,
        tvish=st.booleans(),
        vc_reliable=st.booleans(),
        video_count=video_count_strategy,
        hint_count=st.integers(min_value=0, max_value=5),
    )
    def test_determine_media_type_preference_determinism(
        self,
        season_hint: Optional[int],
        tvish: bool,
        vc_reliable: bool,
        video_count: int,
        hint_count: int,
    ):
        """
        **Feature: tmdb-lookup-refactor, Property 1: Pre-resolve Determinism**
        **Validates: Requirements 1.2, 1.8**
        
        determine_media_type_preference() produces deterministic results.
        """
        hints2 = [f"hint_{i}" for i in range(hint_count)]
        mock_matcher = create_mock_tmdb_matcher(detect_tv_hint_result=False)
        
        # Call twice with same inputs
        result1 = determine_media_type_preference(
            season_hint, tvish, vc_reliable, video_count, hints2, mock_matcher
        )
        result2 = determine_media_type_preference(
            season_hint, tvish, vc_reliable, video_count, hints2, mock_matcher
        )
        
        # Results should be identical
        assert result1 == result2, "Same inputs should produce same outputs"
    
    @settings(max_examples=100)
    @given(
        share_title=filename_strategy,
        hint_name=filename_strategy,
        filename=filename_strategy,
    )
    def test_derive_title_year_determinism(
        self,
        share_title: str,
        hint_name: str,
        filename: str,
    ):
        """
        **Feature: tmdb-lookup-refactor, Property 1: Pre-resolve Determinism**
        **Validates: Requirements 1.2, 1.8**
        
        _derive_title_year_from_evidence_without_tmdbid() produces deterministic results.
        """
        dir_path = ["Season 1", "TV Shows"]
        hints2 = ["hint1", "hint2"]
        
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        mock_matcher = create_mock_tmdb_matcher(
            parse_title_year_result=(share_title, 2024, None)
        )
        
        # Call twice with same inputs
        result1 = _derive_title_year_from_evidence_without_tmdbid(
            share_title, hint_name, filename, dir_path, hints2,
            tmdb_explicit_re, mock_matcher
        )
        result2 = _derive_title_year_from_evidence_without_tmdbid(
            share_title, hint_name, filename, dir_path, hints2,
            tmdb_explicit_re, mock_matcher
        )
        
        # Results should be identical
        assert result1 == result2, "Same inputs should produce same outputs"


# =============================================================================
# Property 2: Pre-resolve Early Return (Requirement 1.7)
# =============================================================================

class TestPreResolveEarlyReturn:
    """
    **Feature: tmdb-lookup-refactor, Property 2: Pre-resolve Early Return**
    **Validates: Requirements 1.7**
    
    When a valid match is found from any source (explicit ID, IMDb, cache),
    the function SHALL return immediately without checking subsequent sources.
    """
    
    @settings(max_examples=100)
    @given(
        tmdb_id=tmdb_id_strategy,
    )
    def test_explicit_tmdb_id_found_first(self, tmdb_id: int):
        """
        **Feature: tmdb-lookup-refactor, Property 2: Pre-resolve Early Return**
        **Validates: Requirements 1.7**
        
        When explicit TMDB ID is found in first source, subsequent sources are not checked.
        """
        # First source has explicit ID
        sources = [
            f"Movie.Name.tmdb-{tmdb_id}.mkv",
            "other_file.mkv",
            "another_file.mkv",
        ]
        
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        
        # Mock matcher should NOT be called for extract_tmdb_id_from_text
        # because explicit pattern matches first
        mock_matcher = MagicMock()
        mock_matcher.extract_tmdb_id_from_text.return_value = None
        
        result_id, is_explicit = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        
        # Should find the explicit ID
        assert result_id == tmdb_id
        assert is_explicit is True
        
        # extract_tmdb_id_from_text should NOT have been called
        # because explicit pattern matched first
        mock_matcher.extract_tmdb_id_from_text.assert_not_called()
    
    @settings(max_examples=100)
    @given(
        imdb_id=st.from_regex(r"tt\d{7,8}", fullmatch=True),
    )
    def test_imdb_id_found_first(self, imdb_id: str):
        """
        **Feature: tmdb-lookup-refactor, Property 2: Pre-resolve Early Return**
        **Validates: Requirements 1.7**
        
        When IMDb ID is found in first source, subsequent sources are not checked.
        """
        sources = [
            f"Movie.Name.{imdb_id}.mkv",
            "other_file.mkv",
            "another_file.mkv",
        ]
        
        # Track call count
        call_count = 0
        
        def mock_extract(text: str) -> Optional[str]:
            nonlocal call_count
            call_count += 1
            if imdb_id in text:
                return imdb_id
            return None
        
        mock_matcher = MagicMock()
        mock_matcher.extract_imdb_id_from_text.side_effect = mock_extract
        
        result = extract_imdb_id(sources, mock_matcher)
        
        # Should find the IMDb ID
        assert result == imdb_id
        
        # Should have stopped after first source (early return)
        assert call_count == 1, "Should stop after finding IMDb ID in first source"


# =============================================================================
# Media Type Preference Tests
# =============================================================================

class TestMediaTypePreference:
    """Tests for media type preference determination."""
    
    @settings(max_examples=100)
    @given(
        season_hint=st.integers(min_value=1, max_value=20),
    )
    def test_season_hint_forces_tv(self, season_hint: int):
        """Season hint always forces TV media type."""
        mock_matcher = create_mock_tmdb_matcher()
        
        result = determine_media_type_preference(
            season_hint_eff=season_hint,
            tvish=False,
            vc_reliable=False,
            video_count=1,
            hints2=[],
            tmdb_matcher=mock_matcher,
        )
        
        assert result == "tv"
    
    @settings(max_examples=100)
    @given(
        video_count=st.integers(min_value=6, max_value=100),
    )
    def test_high_video_count_suggests_tv(self, video_count: int):
        """High video count with reliable flag suggests TV."""
        mock_matcher = create_mock_tmdb_matcher()
        
        result = determine_media_type_preference(
            season_hint_eff=None,
            tvish=False,
            vc_reliable=True,
            video_count=video_count,
            hints2=[],
            tmdb_matcher=mock_matcher,
        )
        
        assert result == "tv"
    
    @settings(max_examples=100)
    @given(
        video_count=st.integers(min_value=0, max_value=5),
    )
    def test_low_video_count_suggests_movie(self, video_count: int):
        """Low video count without other TV evidence suggests movie."""
        mock_matcher = create_mock_tmdb_matcher(detect_tv_hint_result=False)
        
        result = determine_media_type_preference(
            season_hint_eff=None,
            tvish=False,
            vc_reliable=True,
            video_count=video_count,
            hints2=["hint1", "hint2"],
            tmdb_matcher=mock_matcher,
        )
        
        assert result == "movie"
    
    def test_tvish_flag_forces_tv(self):
        """tvish flag forces TV media type."""
        mock_matcher = create_mock_tmdb_matcher()
        
        result = determine_media_type_preference(
            season_hint_eff=None,
            tvish=True,
            vc_reliable=False,
            video_count=1,
            hints2=[],
            tmdb_matcher=mock_matcher,
        )
        
        assert result == "tv"
    
    def test_tv_hint_detected_forces_tv(self):
        """TV hint detection forces TV media type."""
        mock_matcher = create_mock_tmdb_matcher(detect_tv_hint_result=True)
        
        result = determine_media_type_preference(
            season_hint_eff=None,
            tvish=False,
            vc_reliable=False,
            video_count=1,
            hints2=["S01E01.mkv"],
            tmdb_matcher=mock_matcher,
        )
        
        assert result == "tv"


# =============================================================================
# Explicit TMDB ID Extraction Tests
# =============================================================================

class TestExplicitTmdbIdExtraction:
    """Tests for explicit TMDB ID extraction."""
    
    @settings(max_examples=100)
    @given(
        tmdb_id=tmdb_id_strategy,
    )
    def test_explicit_pattern_tmdb_colon(self, tmdb_id: int):
        """Extracts TMDB ID from tmdb:123 pattern."""
        sources = [f"Movie.Name.tmdb:{tmdb_id}.mkv"]
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        mock_matcher = create_mock_tmdb_matcher()
        
        result_id, is_explicit = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        
        assert result_id == tmdb_id
        assert is_explicit is True
    
    @settings(max_examples=100)
    @given(
        tmdb_id=tmdb_id_strategy,
    )
    def test_explicit_pattern_tmdb_dash(self, tmdb_id: int):
        """Extracts TMDB ID from tmdb-123 pattern."""
        sources = [f"Movie.Name.tmdb-{tmdb_id}.mkv"]
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        mock_matcher = create_mock_tmdb_matcher()
        
        result_id, is_explicit = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        
        assert result_id == tmdb_id
        assert is_explicit is True
    
    @settings(max_examples=100)
    @given(
        tmdb_id=tmdb_id_strategy,
    )
    def test_explicit_pattern_tmdbid_brace(self, tmdb_id: int):
        """Extracts TMDB ID from {tmdbid-123} pattern."""
        sources = [f"Movie.Name.{{tmdbid-{tmdb_id}}}.mkv"]
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        mock_matcher = create_mock_tmdb_matcher()
        
        result_id, is_explicit = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        
        assert result_id == tmdb_id
        assert is_explicit is True
    
    @settings(max_examples=100)
    @given(
        tmdb_id=tmdb_id_strategy,
    )
    def test_fallback_to_relaxed_extraction(self, tmdb_id: int):
        """Falls back to relaxed extraction when explicit pattern not found."""
        sources = ["Movie.Name.mkv"]
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        
        # Mock matcher returns ID via relaxed extraction
        mock_matcher = create_mock_tmdb_matcher(extract_tmdb_id_result=tmdb_id)
        
        result_id, is_explicit = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        
        assert result_id == tmdb_id
        assert is_explicit is False  # Not from explicit pattern
    
    def test_no_tmdb_id_found(self):
        """Returns None when no TMDB ID found."""
        sources = ["Movie.Name.mkv", "other_file.mkv"]
        tmdb_explicit_re = re.compile(r"(?i)(?:\{tmdbid-|tmdb[:\-]?\s*)(\d{3,10})")
        mock_matcher = create_mock_tmdb_matcher(extract_tmdb_id_result=None)
        
        result_id, is_explicit = extract_explicit_tmdb_id(sources, tmdb_explicit_re, mock_matcher)
        
        assert result_id is None
        assert is_explicit is False
