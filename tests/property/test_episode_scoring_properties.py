"""Property-based tests for episode scoring functions.

Tests for Requirements 6.2, 6.3, 6.4, 6.5, 13.3 (Episode Scoring).
Uses hypothesis library with minimum 100 iterations per test.
"""
from __future__ import annotations

from hypothesis import given, settings, assume, strategies as st

from application.usecases.share_resolver.episode_scoring import (
    compute_episode_score,
    compute_year_score,
    normalize_episode_set,
    should_boost_by_episode_score,
)
from application.usecases.share_resolver.constants import (
    EPISODE_SCORE_BOOST_THRESHOLD,
    EPISODE_EXCEED_PENALTY_THRESHOLD,
)


# =============================================================================
# Strategies for generating test data
# =============================================================================

# Episode numbers (realistic range)
episode_numbers = st.integers(min_value=1, max_value=100)

# Episode lists
episode_lists = st.lists(episode_numbers, min_size=0, max_size=30)

# Season totals
season_totals = st.integers(min_value=1, max_value=50)

# Years
valid_years = st.integers(min_value=1990, max_value=2030)


# =============================================================================
# Property 7: Episode Score Bounds
# For any TV candidate with episode_score computed, the value SHALL be in [0.0, 1.0].
# Validates: Requirements 6.2, 6.3
# =============================================================================

@given(
    local_episodes=episode_lists,
    season_total=season_totals,
)
@settings(max_examples=100)
def test_episode_score_bounds(local_episodes: list, season_total: int):
    """
    **Feature: tmdb-recognition-optimization, Property 7: Episode Score Bounds**
    **Validates: Requirements 6.2, 6.3**
    
    Episode score must always be in range [0.0, 1.0].
    """
    result = compute_episode_score(local_episodes, season_total)
    
    ep_score = result["episode_score"]
    
    assert 0.0 <= ep_score <= 1.0, f"Episode score out of bounds: {ep_score}"


@given(
    local_episodes=episode_lists,
    season_total=season_totals,
)
@settings(max_examples=100)
def test_episode_score_in_range_count_bounds(local_episodes: list, season_total: int):
    """
    **Feature: tmdb-recognition-optimization, Property 7b: In-Range Count Bounds**
    **Validates: Requirements 6.2**
    
    In-range count must be <= len(local_episodes).
    Note: in_range_count counts how many local episodes fall within [1, season_total],
    not unique episodes, so it can exceed season_total if there are duplicates.
    """
    result = compute_episode_score(local_episodes, season_total)
    
    in_range = result["in_range_count"]
    
    assert in_range <= len(local_episodes), f"In-range count exceeds local episodes"
    # Note: in_range can exceed season_total if local_episodes has duplicates
    # e.g., [1, 1] with season_total=1 gives in_range=2


@given(
    local_episodes=st.lists(episode_numbers, min_size=1, max_size=20),
    season_total=season_totals,
)
@settings(max_examples=100)
def test_episode_score_exceed_penalty(local_episodes: list, season_total: int):
    """
    **Feature: tmdb-recognition-optimization, Property 7c: Exceed Penalty**
    **Validates: Requirements 6.4**
    
    When >20% of episodes exceed season total, penalty should apply.
    """
    # Create episodes that exceed season total
    exceed_episodes = [season_total + i for i in range(1, 10)]
    mixed = local_episodes + exceed_episodes
    
    result = compute_episode_score(mixed, season_total)
    
    exceed_ratio = result["exceed_count"] / len(mixed) if mixed else 0.0
    
    if exceed_ratio > EPISODE_EXCEED_PENALTY_THRESHOLD:
        assert result["exceed_penalty"], "Penalty should apply when exceed ratio > threshold"


# =============================================================================
# Property 15: API Call Limit
# Episode score enrichment SHALL be limited to top 8 candidates.
# Validates: Requirements 6.5, 13.3
# =============================================================================

@given(
    episode_list=st.lists(episode_numbers, min_size=3, max_size=20),
)
@settings(max_examples=100)
def test_normalize_episode_set_unique(episode_list: list):
    """
    **Feature: tmdb-recognition-optimization, Property 15b: Episode Set Normalization**
    **Validates: Requirements 6.5**
    
    Normalized episode set should contain unique sorted values.
    """
    result = normalize_episode_set(episode_list)
    
    # Should be sorted
    assert result == sorted(result), "Episode set should be sorted"
    
    # Should be unique
    assert len(result) == len(set(result)), "Episode set should be unique"


@given(
    episode_list=st.lists(
        st.one_of(
            episode_numbers,
            st.text(min_size=1, max_size=5).filter(lambda x: x.isdigit()),
        ),
        min_size=1,
        max_size=20,
    ),
)
@settings(max_examples=100)
def test_normalize_episode_set_handles_strings(episode_list: list):
    """
    **Feature: tmdb-recognition-optimization, Property 15c: String Episode Handling**
    **Validates: Requirements 6.5**
    
    Normalize should handle both int and string episode numbers.
    """
    result = normalize_episode_set(episode_list)
    
    # All results should be integers
    assert all(isinstance(x, int) for x in result), "All episodes should be integers"
    
    # All should be in valid range
    assert all(0 < x <= 2000 for x in result), "All episodes should be in valid range"


# =============================================================================
# Year Score Tests
# =============================================================================

@given(
    query_year=valid_years,
    candidate_year=valid_years,
)
@settings(max_examples=100)
def test_year_score_bounds(query_year: int, candidate_year: int):
    """
    **Feature: tmdb-recognition-optimization, Property: Year Score Bounds**
    
    Year score must always be in range [0.0, 1.0].
    """
    score = compute_year_score(query_year, candidate_year)
    
    assert 0.0 <= score <= 1.0, f"Year score out of bounds: {score}"


@given(year=valid_years)
@settings(max_examples=100)
def test_year_score_exact_match(year: int):
    """
    **Feature: tmdb-recognition-optimization, Property: Year Exact Match**
    
    Exact year match should return 1.0.
    """
    score = compute_year_score(year, year)
    
    assert score == 1.0, f"Exact year match should be 1.0, got {score}"


@given(
    query_year=valid_years,
)
@settings(max_examples=100)
def test_year_score_none_handling(query_year: int):
    """
    **Feature: tmdb-recognition-optimization, Property: Year None Handling**
    
    None year should return 0.0.
    """
    assert compute_year_score(None, query_year) == 0.0
    assert compute_year_score(query_year, None) == 0.0
    assert compute_year_score(None, None) == 0.0


# =============================================================================
# Boost Threshold Tests
# =============================================================================

@given(
    ep_score=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=100)
def test_should_boost_threshold(ep_score: float):
    """
    **Feature: tmdb-recognition-optimization, Property: Boost Threshold**
    
    Boost should apply only when episode_score >= threshold.
    """
    candidate = {"_episode_score": ep_score}
    
    should_boost = should_boost_by_episode_score(candidate)
    
    if ep_score >= EPISODE_SCORE_BOOST_THRESHOLD:
        assert should_boost, f"Should boost when ep_score={ep_score} >= {EPISODE_SCORE_BOOST_THRESHOLD}"
    else:
        assert not should_boost, f"Should not boost when ep_score={ep_score} < {EPISODE_SCORE_BOOST_THRESHOLD}"
