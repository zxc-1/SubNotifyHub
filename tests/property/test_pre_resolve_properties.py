"""Property-based tests for pre_resolve module.

Tests:
- Property 1: Pre-resolve Determinism (Requirements 1.2, 1.8)
- Property 2: Pre-resolve Early Return (Requirement 1.7)
"""

from __future__ import annotations

import re
from typing import Optional, Tuple
from unittest.mock import MagicMock

from hypothesis import given, settings
from hypothesis import strategies as st

from application.usecases.share_resolver.pre_resolve import (
    determine_media_type_preference,
    extract_explicit_tmdb_id,
    extract_imdb_id,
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
    imdb_id=st.from_regex(r"tt\d{7,8}", fullmatch=True),
)
def test_imdb_id_found_first(imdb_id: str):
    """
    **Feature: tmdb-lookup-refactor, Property 2: Pre-resolve Early Return**
    **Validates: Requirements 1.7（更新后的 IMDb 提取策略）**

    新策略要求：IMDb ID 至少在两个独立来源中出现，才认为可信。
    因此本测试验证：
    - 当 IMDb ID 在前两个来源中出现时，应在第二次命中后立即返回（无需扫描剩余来源）。
    """
    sources = [
        f"Movie.Name.{imdb_id}.mkv",
        f"Hint.Line.{imdb_id}",
        "another_file.mkv",
    ]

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

    assert result == imdb_id

    # 需要两次命中：应在第二个来源命中后提前结束
    assert call_count == 2, "Should stop after second confirmation (two-source rule)"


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
