"""Property-based tests for year affinity adjustments.

Tests for Requirements 5.1, 5.2, 5.3, 5.4, 16.2, 16.3 (Year Affinity).
Uses hypothesis library with minimum 100 iterations per test.
"""
from __future__ import annotations

from hypothesis import given, settings, assume, strategies as st

from application.usecases.share_resolver.stage_strategy import apply_year_affinity as _apply_year_affinity
from application.usecases.share_resolver.constants import (
    YEAR_EXACT_BONUS,
    YEAR_OFF_BY_1_BONUS,
    YEAR_OFF_BY_1_STRICT_PENALTY,
    YEAR_OFF_BY_2_PENALTY,
    YEAR_OFF_BY_3_PENALTY,
    YEAR_MISSING_PENALTY,
)


# =============================================================================
# Strategies for generating test data
# =============================================================================

# Valid years
valid_years = st.integers(min_value=1900, max_value=2030)

# Base scores
base_scores = st.floats(min_value=0.5, max_value=1.0, allow_nan=False, allow_infinity=False)


# =============================================================================
# Property 3: Year Affinity Consistency
# Validates: Requirements 5.1, 5.2, 5.3, 5.4
# =============================================================================

@settings(max_examples=100)
@given(
    base_score=base_scores,
    year=valid_years,
)
def test_property_3_exact_year_match_gives_bonus(base_score: float, year: int):
    """Exact year match should give a bonus.
    
    Property: When query_year == candidate_year, the adjusted score should be
    higher than the base score by YEAR_EXACT_BONUS.
    """
    # Act
    adjusted, reason = _apply_year_affinity(base_score, year, year)
    
    # Assert
    expected = base_score + YEAR_EXACT_BONUS
    assert abs(adjusted - expected) < 1e-9, (
        f"Expected {expected}, got {adjusted} for exact year match"
    )
    assert reason == "year_exact_match"


@settings(max_examples=100)
@given(
    base_score=base_scores,
    year=valid_years,
)
def test_property_3_off_by_1_year_gives_bonus(base_score: float, year: int):
    """Off by 1 year should give a small bonus (non-strict mode).
    
    Property: When |query_year - candidate_year| == 1 and strict_year=False,
    the adjusted score should be higher than base by YEAR_OFF_BY_1_BONUS.
    """
    candidate_year = year + 1
    assume(1900 <= candidate_year <= 2030)
    
    # Act
    adjusted, reason = _apply_year_affinity(base_score, year, candidate_year, strict_year=False)
    
    # Assert
    expected = base_score + YEAR_OFF_BY_1_BONUS
    assert abs(adjusted - expected) < 1e-9, (
        f"Expected {expected}, got {adjusted} for off-by-1 year"
    )
    assert reason == "year_off_by_1"


@settings(max_examples=100)
@given(
    base_score=base_scores,
    year=valid_years,
)
def test_property_3_off_by_2_years_gives_penalty(base_score: float, year: int):
    """Off by 2 years should give a penalty.
    
    Property: When |query_year - candidate_year| == 2,
    the adjusted score should be lower than base by YEAR_OFF_BY_2_PENALTY.
    """
    candidate_year = year + 2
    assume(1900 <= candidate_year <= 2030)
    
    # Act
    adjusted, reason = _apply_year_affinity(base_score, year, candidate_year)
    
    # Assert
    expected = base_score + YEAR_OFF_BY_2_PENALTY
    assert abs(adjusted - expected) < 1e-9, (
        f"Expected {expected}, got {adjusted} for off-by-2 years"
    )
    assert reason == "year_off_by_2"


@settings(max_examples=100)
@given(
    base_score=base_scores,
    year=valid_years,
)
def test_property_3_missing_candidate_year_gives_penalty(base_score: float, year: int):
    """Missing candidate year should give a penalty.
    
    Property: When candidate_year is None, the adjusted score should be
    lower than base by YEAR_MISSING_PENALTY.
    """
    # Act
    adjusted, reason = _apply_year_affinity(base_score, year, None)
    
    # Assert
    expected = base_score + YEAR_MISSING_PENALTY
    assert abs(adjusted - expected) < 1e-9, (
        f"Expected {expected}, got {adjusted} for missing candidate year"
    )
    assert reason == "candidate_year_missing"


@settings(max_examples=100)
@given(
    base_score=base_scores,
    candidate_year=valid_years,
)
def test_property_3_no_query_year_no_adjustment(base_score: float, candidate_year: int):
    """No query year should result in no adjustment.
    
    Property: When query_year is None, the score should remain unchanged.
    """
    # Act
    adjusted, reason = _apply_year_affinity(base_score, None, candidate_year)
    
    # Assert
    assert abs(adjusted - base_score) < 1e-9, (
        f"Expected {base_score}, got {adjusted} when no query year"
    )
    assert reason == "no_query_year"


# =============================================================================
# Property 4: Strict Year Penalty
# Validates: Requirements 16.2, 16.3
# =============================================================================

@settings(max_examples=100)
@given(
    base_score=base_scores,
    year=valid_years,
)
def test_property_4_strict_year_off_by_1_gives_penalty(base_score: float, year: int):
    """Off by 1 year in strict mode should give a penalty.
    
    Property: When |query_year - candidate_year| == 1 and strict_year=True,
    the adjusted score should be lower than base by YEAR_OFF_BY_1_STRICT_PENALTY.
    """
    candidate_year = year + 1
    assume(1900 <= candidate_year <= 2030)
    
    # Act
    adjusted, reason = _apply_year_affinity(base_score, year, candidate_year, strict_year=True)
    
    # Assert
    expected = base_score + YEAR_OFF_BY_1_STRICT_PENALTY
    assert abs(adjusted - expected) < 1e-9, (
        f"Expected {expected}, got {adjusted} for strict off-by-1 year"
    )
    assert reason == "year_off_by_1_strict"


@settings(max_examples=100)
@given(
    base_score=base_scores,
    year=valid_years,
)
def test_property_4_strict_exact_match_same_as_non_strict(base_score: float, year: int):
    """Exact year match should be the same in strict and non-strict mode.
    
    Property: When query_year == candidate_year, strict_year should not affect
    the bonus.
    """
    # Act
    adjusted_strict, _ = _apply_year_affinity(base_score, year, year, strict_year=True)
    adjusted_normal, _ = _apply_year_affinity(base_score, year, year, strict_year=False)
    
    # Assert
    assert abs(adjusted_strict - adjusted_normal) < 1e-9, (
        f"Strict and non-strict should be same for exact match: "
        f"strict={adjusted_strict}, normal={adjusted_normal}"
    )


# =============================================================================
# Additional Properties for Year Affinity
# =============================================================================

@settings(max_examples=100)
@given(
    base_score=base_scores,
    year=valid_years,
    diff=st.integers(min_value=4, max_value=10),
)
def test_large_year_diff_gives_increasing_penalty(base_score: float, year: int, diff: int):
    """Large year differences should give increasing penalties.
    
    Property: When |query_year - candidate_year| > 3, the penalty should
    increase with the difference.
    """
    candidate_year = year + diff
    assume(1900 <= candidate_year <= 2030)
    
    # Act
    adjusted, reason = _apply_year_affinity(base_score, year, candidate_year)
    
    # Assert
    assert adjusted < base_score, (
        f"Expected penalty for {diff} year difference, got {adjusted} vs base {base_score}"
    )
    assert f"year_off_by_{diff}" == reason


@settings(max_examples=100)
@given(
    base_score=base_scores,
    year=valid_years,
)
def test_year_affinity_is_symmetric(base_score: float, year: int):
    """Year affinity should be symmetric (year+1 same as year-1).
    
    Property: The adjustment for query_year=Y, candidate_year=Y+1 should be
    the same as query_year=Y, candidate_year=Y-1.
    """
    assume(1901 <= year <= 2029)  # Ensure both +1 and -1 are valid
    
    # Act
    adjusted_plus, _ = _apply_year_affinity(base_score, year, year + 1)
    adjusted_minus, _ = _apply_year_affinity(base_score, year, year - 1)
    
    # Assert
    assert abs(adjusted_plus - adjusted_minus) < 1e-9, (
        f"Year affinity should be symmetric: +1={adjusted_plus}, -1={adjusted_minus}"
    )
