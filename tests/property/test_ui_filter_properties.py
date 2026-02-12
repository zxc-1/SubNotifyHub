"""Property-based tests for ui_filter module.

Tests:
- Property 8: UI Filter Top-1 Inclusion (Requirement 5.5)
- Property 9: UI Filter Threshold (Requirements 5.2, 5.4)
- Property 10: UI Filter Limit (Requirement 5.6)
"""

from __future__ import annotations

from typing import Any, Dict, List

import pytest
from hypothesis import given, strategies as st, settings, assume, HealthCheck

from application.usecases.share_resolver.ui_filter import (
    filter_for_ui,
    is_ui_keepable,
    get_ui_candidates,
    compute_ui_stats,
    DEFAULT_MIN_SCORE,
    DEFAULT_MIN_COVERAGE,
    DEFAULT_MAX_SHOW,
)


# =============================================================================
# Strategies
# =============================================================================

# Score strategy (valid range)
score_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)

# Coverage strategy (valid range)
coverage_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False)

# Title strategy (non-garbage titles - simple ASCII letters)
valid_title_strategy = st.text(
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
    min_size=5,
    max_size=20,
)

# TMDB ID strategy
tmdb_id_strategy = st.integers(min_value=1, max_value=999999)


# Candidate strategy
@st.composite
def candidate_strategy(draw, title=None):
    """Generate a valid TMDB candidate dict."""
    return {
        "id": draw(tmdb_id_strategy),
        "tmdb_id": draw(tmdb_id_strategy),
        "media_type": draw(st.sampled_from(["tv", "movie"])),
        "title": title or draw(valid_title_strategy),
        "name": title or draw(valid_title_strategy),
        "score": draw(score_strategy),
        "coverage": draw(coverage_strategy),
        "_fused_score": draw(st.one_of(st.none(), score_strategy)),
    }


# Candidate list strategy
@st.composite
def candidate_list_strategy(draw, min_size=0, max_size=15):
    """Generate a list of candidates."""
    num = draw(st.integers(min_value=min_size, max_value=max_size))
    return [draw(candidate_strategy()) for _ in range(num)]


# High-score candidate strategy (passes threshold)
@st.composite
def high_score_candidate_strategy(draw):
    """Generate a candidate that passes threshold."""
    return {
        "id": draw(tmdb_id_strategy),
        "tmdb_id": draw(tmdb_id_strategy),
        "media_type": draw(st.sampled_from(["tv", "movie"])),
        "title": draw(valid_title_strategy),
        "name": draw(valid_title_strategy),
        "score": draw(st.floats(min_value=0.65, max_value=1.0, allow_nan=False, allow_infinity=False)),
        "coverage": draw(st.floats(min_value=0.50, max_value=1.0, allow_nan=False, allow_infinity=False)),
        "_fused_score": draw(st.floats(min_value=0.65, max_value=1.0, allow_nan=False, allow_infinity=False)),
    }


# Low-score candidate strategy (below threshold)
@st.composite
def low_score_candidate_strategy(draw):
    """Generate a candidate that fails threshold."""
    return {
        "id": draw(tmdb_id_strategy),
        "tmdb_id": draw(tmdb_id_strategy),
        "media_type": draw(st.sampled_from(["tv", "movie"])),
        "title": draw(valid_title_strategy),
        "name": draw(valid_title_strategy),
        "score": draw(st.floats(min_value=0.0, max_value=0.55, allow_nan=False, allow_infinity=False)),
        "coverage": draw(st.floats(min_value=0.0, max_value=0.40, allow_nan=False, allow_infinity=False)),
        "_fused_score": draw(st.floats(min_value=0.0, max_value=0.55, allow_nan=False, allow_infinity=False)),
    }


# =============================================================================
# Property 8: UI Filter Top-1 Inclusion (Requirement 5.5)
# =============================================================================

class TestUIFilterTop1Inclusion:
    """
    **Feature: tmdb-lookup-refactor, Property 8: UI Filter Top-1 Inclusion**
    **Validates: Requirements 5.5**
    
    For any candidate list with at least one candidate, the UI filter SHALL
    always include the top-1 candidate in the show list, regardless of
    whether it passes the threshold.
    """
    
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    @given(candidates=candidate_list_strategy(min_size=1, max_size=15))
    def test_top1_always_included(self, candidates: List[Dict[str, Any]]):
        """
        **Feature: tmdb-lookup-refactor, Property 8: UI Filter Top-1 Inclusion**
        **Validates: Requirements 5.5**
        
        Top-1 candidate is always in the result.
        """
        assume(len(candidates) >= 1)
        
        # Sort by score descending (as expected input)
        candidates = sorted(
            candidates,
            key=lambda x: float(
                x.get("_fused_score")
                if x.get("_fused_score") is not None
                else x.get("score") or 0
            ),
            reverse=True,
        )
        
        top1 = candidates[0]
        result = filter_for_ui(candidates)
        
        # Top-1 should be in result
        assert top1 in result, "Top-1 should always be included"
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_top1_included_even_below_threshold(self, data):
        """
        **Feature: tmdb-lookup-refactor, Property 8: UI Filter Top-1 Inclusion**
        **Validates: Requirements 5.5**
        
        Top-1 is included even when below threshold.
        """
        # Create a low-score top-1 and some high-score others
        top1 = data.draw(low_score_candidate_strategy())
        top1["_fused_score"] = 0.90  # Make it top-1 by fused score
        
        others = [data.draw(high_score_candidate_strategy()) for _ in range(3)]
        for c in others:
            c["_fused_score"] = 0.50  # Lower than top1
        
        candidates = [top1] + others
        
        result = filter_for_ui(candidates)
        
        # Top-1 should be in result
        assert top1 in result, "Top-1 should be included even if below threshold"
    
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    @given(candidates=candidate_list_strategy(min_size=1, max_size=15))
    def test_top1_at_position_zero_or_included(self, candidates: List[Dict[str, Any]]):
        """
        **Feature: tmdb-lookup-refactor, Property 8: UI Filter Top-1 Inclusion**
        **Validates: Requirements 5.5**
        
        Top-1 is either at position 0 or somewhere in the result.
        """
        assume(len(candidates) >= 1)
        
        # Sort by score descending
        candidates = sorted(
            candidates,
            key=lambda x: float(
                x.get("_fused_score")
                if x.get("_fused_score") is not None
                else x.get("score") or 0
            ),
            reverse=True,
        )
        
        top1 = candidates[0]
        result = filter_for_ui(candidates)
        
        # Top-1 should be somewhere in result
        assert any(
            c.get("id") == top1.get("id") and c.get("media_type") == top1.get("media_type")
            for c in result
        ), "Top-1 should be in result"


# =============================================================================
# Property 9: UI Filter Threshold (Requirements 5.2, 5.4)
# =============================================================================

class TestUIFilterThreshold:
    """
    **Feature: tmdb-lookup-refactor, Property 9: UI Filter Threshold**
    **Validates: Requirements 5.2, 5.4**
    
    For any candidate list, all candidates in the show list (except top-1)
    SHALL have score >= 0.60 AND coverage >= 0.45, OR the show list SHALL
    contain only raw top-N candidates when no candidates pass the threshold.
    """
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_threshold_applied_correctly(self, data):
        """
        **Feature: tmdb-lookup-refactor, Property 9: UI Filter Threshold**
        **Validates: Requirements 5.2, 5.4**
        
        Non-top-1 candidates pass threshold or fallback to raw.
        """
        # Mix of high and low score candidates
        high = [data.draw(high_score_candidate_strategy()) for _ in range(3)]
        low = [data.draw(low_score_candidate_strategy()) for _ in range(3)]
        
        candidates = high + low
        
        # Sort by fused score
        candidates = sorted(
            candidates,
            key=lambda x: float(
                x.get("_fused_score")
                if x.get("_fused_score") is not None
                else x.get("score") or 0
            ),
            reverse=True,
        )
        
        top1 = candidates[0]
        result = filter_for_ui(candidates)
        
        # Check non-top-1 candidates
        for c in result:
            if c is top1:
                continue  # Top-1 is exempt
            
            # Should pass threshold
            assert is_ui_keepable(c), \
                f"Non-top-1 candidate should pass threshold: score={c.get('score')}, coverage={c.get('coverage')}"
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_fallback_when_none_pass(self, data):
        """
        **Feature: tmdb-lookup-refactor, Property 9: UI Filter Threshold**
        **Validates: Requirements 5.2, 5.4**
        
        When no candidates pass threshold, show raw top-N.
        """
        # All low-score candidates
        candidates = [data.draw(low_score_candidate_strategy()) for _ in range(5)]
        
        # Sort by fused score
        candidates = sorted(
            candidates,
            key=lambda x: float(
                x.get("_fused_score")
                if x.get("_fused_score") is not None
                else x.get("score") or 0
            ),
            reverse=True,
        )
        
        result = filter_for_ui(candidates)
        
        # Should return raw top-N (up to max_show)
        expected_count = min(len(candidates), DEFAULT_MAX_SHOW)
        assert len(result) == expected_count, \
            f"Should return top-{expected_count} when none pass threshold"
    
    @settings(max_examples=100)
    @given(
        min_score=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
        min_coverage=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
    )
    def test_custom_thresholds(self, min_score: float, min_coverage: float):
        """
        **Feature: tmdb-lookup-refactor, Property 9: UI Filter Threshold**
        **Validates: Requirements 5.2, 5.4**
        
        Custom thresholds are respected.
        """
        # Create candidates with known scores
        candidates = [
            {"id": 1, "title": "Movie One", "score": 0.8, "coverage": 0.7, "_fused_score": 0.8},
            {"id": 2, "title": "Movie Two", "score": 0.5, "coverage": 0.4, "_fused_score": 0.5},
            {"id": 3, "title": "Movie Three", "score": 0.3, "coverage": 0.2, "_fused_score": 0.3},
        ]
        
        result = filter_for_ui(candidates, min_score=min_score, min_coverage=min_coverage)
        
        # Result should not be empty (at least top-1 or fallback)
        assert len(result) >= 1


# =============================================================================
# Property 10: UI Filter Limit (Requirement 5.6)
# =============================================================================

class TestUIFilterLimit:
    """
    **Feature: tmdb-lookup-refactor, Property 10: UI Filter Limit**
    **Validates: Requirements 5.6**
    
    For any candidate list, the show list SHALL never exceed 8 candidates.
    """
    
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    @given(candidates=candidate_list_strategy(min_size=0, max_size=20))
    def test_max_show_limit(self, candidates: List[Dict[str, Any]]):
        """
        **Feature: tmdb-lookup-refactor, Property 10: UI Filter Limit**
        **Validates: Requirements 5.6**
        
        Result never exceeds max_show (default 8).
        """
        result = filter_for_ui(candidates)
        
        assert len(result) <= DEFAULT_MAX_SHOW, \
            f"Result should not exceed {DEFAULT_MAX_SHOW}, got {len(result)}"
    
    @settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
    @given(
        candidates=candidate_list_strategy(min_size=10, max_size=20),
        max_show=st.integers(min_value=1, max_value=20),
    )
    def test_custom_max_show(self, candidates: List[Dict[str, Any]], max_show: int):
        """
        **Feature: tmdb-lookup-refactor, Property 10: UI Filter Limit**
        **Validates: Requirements 5.6**
        
        Custom max_show is respected.
        """
        result = filter_for_ui(candidates, max_show=max_show)
        
        assert len(result) <= max_show, \
            f"Result should not exceed {max_show}, got {len(result)}"
    
    @settings(max_examples=100)
    @given(data=st.data())
    def test_limit_with_many_passing(self, data):
        """
        **Feature: tmdb-lookup-refactor, Property 10: UI Filter Limit**
        **Validates: Requirements 5.6**
        
        Limit applies even when many candidates pass threshold.
        """
        # Create many high-score candidates
        candidates = [data.draw(high_score_candidate_strategy()) for _ in range(15)]
        
        result = filter_for_ui(candidates)
        
        assert len(result) <= DEFAULT_MAX_SHOW, \
            f"Result should not exceed {DEFAULT_MAX_SHOW} even with many passing"


# =============================================================================
# Additional Tests
# =============================================================================

class TestIsUIKeepable:
    """Tests for is_ui_keepable function."""
    
    def test_passes_threshold(self):
        """Candidate with high score and coverage passes."""
        candidate = {
            "title": "Good Movie",
            "score": 0.75,
            "coverage": 0.60,
        }
        assert is_ui_keepable(candidate) is True
    
    def test_fails_score_threshold(self):
        """Candidate with low score fails."""
        candidate = {
            "title": "Good Movie",
            "score": 0.50,
            "coverage": 0.60,
        }
        assert is_ui_keepable(candidate) is False
    
    def test_fails_coverage_threshold(self):
        """Candidate with low coverage fails."""
        candidate = {
            "title": "Good Movie",
            "score": 0.75,
            "coverage": 0.30,
        }
        assert is_ui_keepable(candidate) is False
    
    def test_garbage_title_fails(self):
        """Candidate with garbage title fails."""
        candidate = {
            "title": "1080p",  # Garbage title
            "score": 0.90,
            "coverage": 0.80,
        }
        assert is_ui_keepable(candidate) is False
    
    def test_fused_score_preferred(self):
        """_fused_score is used when available."""
        candidate = {
            "title": "Good Movie",
            "score": 0.50,  # Below threshold
            "coverage": 0.60,
            "_fused_score": 0.75,  # Above threshold
        }
        assert is_ui_keepable(candidate) is True


class TestGetUICandidates:
    """Tests for get_ui_candidates function."""
    
    def test_returns_metadata(self):
        """Returns dict with metadata."""
        candidates = [
            {"id": 1, "title": "Movie", "score": 0.8, "coverage": 0.7},
        ]
        
        result = get_ui_candidates(candidates)
        
        assert "candidates" in result
        assert "total_count" in result
        assert "filtered_count" in result
        assert "threshold_applied" in result
        assert "top1_included" in result
    
    def test_empty_input(self):
        """Handles empty input."""
        result = get_ui_candidates([])
        
        assert result["candidates"] == []
        assert result["total_count"] == 0


class TestComputeUIStats:
    """Tests for compute_ui_stats function."""
    
    def test_computes_stats(self):
        """Computes correct statistics."""
        candidates = [
            {"id": 1, "title": "High Score", "score": 0.8, "coverage": 0.7},
            {"id": 2, "title": "Low Score", "score": 0.4, "coverage": 0.3},
        ]
        
        stats = compute_ui_stats(candidates)
        
        assert stats["total"] == 2
        assert stats["above_threshold"] == 1
        assert stats["below_threshold"] == 1
    
    def test_empty_input(self):
        """Handles empty input."""
        stats = compute_ui_stats([])
        
        assert stats["total"] == 0
        assert stats["above_threshold"] == 0
