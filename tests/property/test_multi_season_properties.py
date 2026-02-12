"""Property-based tests for multi-season/part detection.

Tests for Requirements 11.1, 11.2, 11.4 (Multi-Season, Mixed Content, Part Movies).
Uses hypothesis library with minimum 100 iterations per test.
"""
from __future__ import annotations

import re
from hypothesis import given, settings, assume, strategies as st

from application.usecases.share_resolver.hints import (
    _detect_multi_season_markers,
    _detect_mixed_content,
    _detect_part_markers,
    _detect_regional_version,
)


# =============================================================================
# Strategies for generating test data
# =============================================================================

# Season numbers
season_numbers = st.integers(min_value=1, max_value=20)

# Part numbers
part_numbers = st.integers(min_value=1, max_value=5)

# Episode numbers
episode_numbers = st.integers(min_value=1, max_value=24)

# Base title (Latin)
base_title = st.text(
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
    min_size=4,
    max_size=20,
).filter(lambda x: len(x.strip()) >= 4)


# =============================================================================
# Property 11: Multi-Season Preference
# Validates: Requirements 11.1
# =============================================================================

@settings(max_examples=100)
@given(
    seasons=st.lists(season_numbers, min_size=2, max_size=5, unique=True),
)
def test_property_11_multi_season_detection(seasons: list[int]):
    """Multiple season markers should be detected correctly.
    
    Property: When evidence contains multiple season markers (S01, S02, etc.),
    _detect_multi_season_markers should return is_multi_season=True and
    list all detected seasons.
    """
    # Generate evidence texts with season markers
    texts = [f"Show.S{s:02d}E01.mkv" for s in seasons]
    
    # Act
    result = _detect_multi_season_markers(texts)
    
    # Assert
    assert result["is_multi_season"] is True, (
        f"Expected is_multi_season=True for seasons {seasons}"
    )
    assert set(result["seasons"]) == set(seasons), (
        f"Expected seasons {sorted(seasons)}, got {result['seasons']}"
    )
    # Recommended should be the lowest season
    assert result["recommended_season"] == min(seasons), (
        f"Expected recommended_season={min(seasons)}, got {result['recommended_season']}"
    )


@settings(max_examples=100)
@given(season=season_numbers)
def test_property_11_single_season_not_multi(season: int):
    """Single season should not be marked as multi-season.
    
    Property: When evidence contains only one season marker,
    is_multi_season should be False.
    """
    texts = [
        f"Show.S{season:02d}E01.mkv",
        f"Show.S{season:02d}E02.mkv",
        f"Show.S{season:02d}E03.mkv",
    ]
    
    # Act
    result = _detect_multi_season_markers(texts)
    
    # Assert
    assert result["is_multi_season"] is False, (
        f"Expected is_multi_season=False for single season {season}"
    )
    assert result["seasons"] == [season], (
        f"Expected seasons [{season}], got {result['seasons']}"
    )


# =============================================================================
# Property 18: Mixed Content Blocking
# Validates: Requirements 11.2
# =============================================================================

@settings(max_examples=100)
@given(
    title=base_title,
    season=season_numbers,
    episode=episode_numbers,
)
def test_property_18_tv_content_detection(title: str, season: int, episode: int):
    """TV content should be detected correctly.
    
    Property: Evidence with TV markers (SxxExx) should have has_tv_markers=True.
    """
    title = title.strip()
    texts = [f"{title}.S{season:02d}E{episode:02d}.1080p.mkv"]
    
    # Act
    result = _detect_mixed_content(texts)
    
    # Assert
    assert result["has_tv_markers"] is True, (
        f"Expected has_tv_markers=True for {texts}"
    )


@settings(max_examples=100)
@given(title=base_title)
def test_property_18_movie_content_detection(title: str):
    """Movie content should be detected correctly.
    
    Property: Evidence with movie markers (BluRay, REMUX, etc.) should have
    has_movie_markers=True.
    """
    title = title.strip()
    texts = [f"{title}.2024.1080p.BluRay.REMUX.mkv"]
    
    # Act
    result = _detect_mixed_content(texts)
    
    # Assert
    assert result["has_movie_markers"] is True, (
        f"Expected has_movie_markers=True for {texts}"
    )


@settings(max_examples=100)
@given(
    title=base_title,
    season=season_numbers,
    episode=episode_numbers,
)
def test_property_18_mixed_content_detection(title: str, season: int, episode: int):
    """Mixed content (TV + Movie markers) should be detected.
    
    Property: Evidence with both TV and movie markers should have is_mixed=True.
    """
    title = title.strip()
    texts = [
        f"{title}.S{season:02d}E{episode:02d}.1080p.mkv",  # TV marker
        f"{title}.2024.1080p.BluRay.REMUX.mkv",            # Movie marker
    ]
    
    # Act
    result = _detect_mixed_content(texts)
    
    # Assert
    assert result["is_mixed"] is True, (
        f"Expected is_mixed=True for mixed content {texts}"
    )


# =============================================================================
# Property 19: Part Movie Blocking
# Validates: Requirements 11.4
# =============================================================================

@settings(max_examples=100)
@given(
    title=base_title,
    part=part_numbers,
)
def test_property_19_part_marker_detection(title: str, part: int):
    """Part markers should be detected correctly.
    
    Property: Evidence with Part markers (Part 1, Part 2, etc.) should have
    has_part_marker=True.
    """
    title = title.strip()
    
    # Test various part marker formats
    formats = [
        f"{title}.Part.{part}.mkv",
        f"{title}.Part{part}.mkv",
        f"{title}.Pt.{part}.mkv",
        f"{title} 第{part}部.mkv",
    ]
    
    for text in formats:
        texts = [text]
        
        # Act
        result = _detect_part_markers(texts)
        
        # Assert
        assert result["has_part_marker"] is True, (
            f"Expected has_part_marker=True for {text}"
        )
        assert part in result["part_numbers"], (
            f"Expected part {part} in part_numbers for {text}, got {result['part_numbers']}"
        )


@settings(max_examples=100)
@given(
    title=base_title,
    season=season_numbers,
    episode=episode_numbers,
)
def test_property_19_no_false_positive_part_detection(title: str, season: int, episode: int):
    """Regular episode markers should not trigger part detection.
    
    Property: Evidence with only SxxExx markers should have has_part_marker=False.
    """
    title = title.strip()
    texts = [f"{title}.S{season:02d}E{episode:02d}.mkv"]
    
    # Act
    result = _detect_part_markers(texts)
    
    # Assert
    assert result["has_part_marker"] is False, (
        f"Expected has_part_marker=False for {texts}, got {result}"
    )


# =============================================================================
# Additional Properties for Regional Version Detection
# =============================================================================

@settings(max_examples=100)
@given(
    title=base_title,
    region=st.sampled_from(["US", "UK", "AU", "JP", "KR"]),
)
def test_regional_version_detection(title: str, region: str):
    """Regional markers should be detected correctly.
    
    Property: Evidence with regional markers should have has_regional_marker=True.
    """
    title = title.strip()
    texts = [f"{title}.{region}.S01E01.mkv"]
    
    # Act
    result = _detect_regional_version(texts)
    
    # Assert
    assert result["has_regional_marker"] is True, (
        f"Expected has_regional_marker=True for {texts}"
    )
    assert region in result["regions"], (
        f"Expected region {region} in regions for {texts}, got {result['regions']}"
    )


@settings(max_examples=100)
@given(
    title=base_title,
    season=season_numbers,
)
def test_no_false_positive_regional_detection(title: str, season: int):
    """Regular content should not trigger regional detection.
    
    Property: Evidence without regional markers should have has_regional_marker=False.
    """
    title = title.strip()
    # Ensure title doesn't accidentally contain region codes
    assume("US" not in title.upper())
    assume("UK" not in title.upper())
    assume("AU" not in title.upper())
    assume("JP" not in title.upper())
    assume("KR" not in title.upper())
    assume("CN" not in title.upper())
    assume("CA" not in title.upper())
    assume("GB" not in title.upper())
    
    texts = [f"{title}.S{season:02d}E01.1080p.mkv"]
    
    # Act
    result = _detect_regional_version(texts)
    
    # Assert
    assert result["has_regional_marker"] is False, (
        f"Expected has_regional_marker=False for {texts}, got {result}"
    )
