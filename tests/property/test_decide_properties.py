"""Property-based tests for decide.py decision logic.

Tests:
- Property 14: Evidence Level Auto-Pick Gating (Requirements 10.2, 15.1)
- Property 20: Collision Risk Gate (Requirements 15.2)
- Property 21: Mixed Content Gate (Requirements 15.3) - via autopick module
- Property 22: Part Movie Gate (Requirements 15.4) - via autopick module

These tests focus on the extracted functions in decide.py:
- _episode_aware_fastpass()
- _is_collision_risky()
- _single_candidate_auto_upgrade() (async, tested via integration)
"""

from __future__ import annotations

import pytest
from hypothesis import given, strategies as st, settings, assume

from application.usecases.share_resolver.decide import (
    _episode_aware_fastpass,
    _is_collision_risky,
    _get_coverage,
    _COLLISION_TOKENS,
)
from application.usecases.share_resolver.constants import (
    DECIDE_FASTPASS_STRICT_MIN_SCORE,
    DECIDE_FASTPASS_STRICT_MIN_EPISODE_SCORE,
    DECIDE_FASTPASS_STRICT_MIN_GAP,
    DECIDE_FASTPASS_STRICT_MIN_COVERAGE,
    DECIDE_FASTPASS_BATCH_MIN_STANDARD_RATE,
    DECIDE_FASTPASS_BATCH_MIN_EPISODES,
    DECIDE_FASTPASS_BATCH_MIN_EPISODE_COVERAGE,
    DECIDE_FASTPASS_BATCH_MIN_SCORE,
    DECIDE_FASTPASS_BATCH_MIN_EPISODE_SCORE,
    DECIDE_FASTPASS_BATCH_MIN_GAP,
    DECIDE_FASTPASS_BATCH_MIN_COVERAGE,
    DECIDE_SINGLE_UPGRADE_MIN_SCORE,
    DECIDE_SINGLE_UPGRADE_MIN_COVERAGE,
    DECIDE_SINGLE_UPGRADE_COLLISION_MIN_SCORE,
    DECIDE_SINGLE_UPGRADE_COLLISION_MIN_COVERAGE,
    DECIDE_MIN_EVIDENCE_LEVEL,
    DECIDE_EVIDENCE_GATE_LEVEL,
)


# =============================================================================
# Strategies
# =============================================================================

evidence_level_strategy = st.integers(min_value=0, max_value=3)

score_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)

coverage_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)

season_strategy = st.integers(min_value=1, max_value=20)

episode_list_strategy = st.lists(
    st.integers(min_value=1, max_value=50),
    min_size=0,
    max_size=30,
    unique=True,
)

# Collision-risky title strategy
collision_risky_title_strategy = st.sampled_from([
    "Love", "Family", "Home", "World", "Life", "Day", "Night",
    "Story", "Journey", "Man", "One", "The One",
    "爱情", "家庭", "世界", "人生", "故事", "旅程", "男人", "一个",
])

# Safe title strategy (unique, non-collision-risky)
safe_title_strategy = st.sampled_from([
    "Breaking Bad", "Game of Thrones", "The Mandalorian",
    "Stranger Things", "The Witcher", "Squid Game",
    "流浪地球", "三体", "庆余年", "琅琊榜", "甄嬛传",
])


def make_candidate(
    tmdb_id: int = 12345,
    media_type: str = "tv",
    title: str = "Test Show",
    score: float = 0.9,
    coverage: float = 0.8,
    episode_score: float = 0.5,
    fused_score: float | None = None,
    year: int | None = 2024,
) -> dict:
    """Create a candidate dict for testing."""
    return {
        "tmdb_id": tmdb_id,
        "media_type": media_type,
        "title": title,
        "score": score,
        "coverage": coverage,
        "_episode_score": episode_score,
        "_fused_score": fused_score if fused_score is not None else score,
        "year": year,
    }


# =============================================================================
# Property 14: Evidence Level Auto-Pick Gating
# =============================================================================

class TestEvidenceLevelGating:
    """
    **Feature: share-resolver-optimization, Property 14: Evidence Level Auto-Pick Gating**
    **Validates: Requirements 10.2, 15.1**
    
    For any resolution where evidence_level <= L1, auto-pick SHALL be blocked
    regardless of candidate scores.
    """
    
    @settings(max_examples=20)
    @given(
        evidence_level=st.integers(min_value=0, max_value=DECIDE_EVIDENCE_GATE_LEVEL),
        score=st.floats(min_value=0.95, max_value=1.0, allow_nan=False),
        coverage=st.floats(min_value=0.95, max_value=1.0, allow_nan=False),
        episode_score=st.floats(min_value=0.5, max_value=1.0, allow_nan=False),
    )
    def test_low_evidence_blocks_fastpass(
        self, evidence_level: int, score: float, coverage: float, episode_score: float
    ):
        """
        **Feature: share-resolver-optimization, Property 14: Evidence Level Auto-Pick Gating**
        **Validates: Requirements 10.2, 15.1**
        
        Episode-aware fast-pass SHALL be blocked when evidence_level <= L1,
        even with perfect scores.
        """
        cands = [make_candidate(
            score=score,
            coverage=coverage,
            episode_score=episode_score,
            fused_score=score,
        )]
        
        result = _episode_aware_fastpass(
            cands_all=cands,
            used_season=1,
            ev_level=evidence_level,
            count_mismatch=False,
            standard_rate=0.95,
            episode_set=list(range(1, 13)),
            episode_best_files=[{"ep": i} for i in range(1, 13)],
        )
        
        assert not result, f"Fast-pass should be blocked at evidence level {evidence_level}"
    
    @settings(max_examples=20)
    @given(
        evidence_level=st.integers(min_value=DECIDE_MIN_EVIDENCE_LEVEL, max_value=3),
        score=st.floats(
            min_value=DECIDE_FASTPASS_STRICT_MIN_SCORE,
            max_value=1.0,
            allow_nan=False,
        ),
        coverage=st.floats(
            min_value=DECIDE_FASTPASS_STRICT_MIN_COVERAGE,
            max_value=1.0,
            allow_nan=False,
        ),
        episode_score=st.floats(
            min_value=DECIDE_FASTPASS_STRICT_MIN_EPISODE_SCORE,
            max_value=1.0,
            allow_nan=False,
        ),
    )
    def test_high_evidence_allows_fastpass(
        self, evidence_level: int, score: float, coverage: float, episode_score: float
    ):
        """High evidence level allows fast-pass when scores meet thresholds."""
        # Create two candidates with sufficient gap
        cands = [
            make_candidate(
                score=score,
                coverage=coverage,
                episode_score=episode_score,
                fused_score=score,
            ),
            make_candidate(
                tmdb_id=99999,
                score=score - 0.15,  # Ensure gap >= 0.10
                coverage=coverage - 0.1,
                episode_score=episode_score - 0.1,
                fused_score=score - 0.15,
            ),
        ]
        
        result = _episode_aware_fastpass(
            cands_all=cands,
            used_season=1,
            ev_level=evidence_level,
            count_mismatch=False,
            standard_rate=0.95,
            episode_set=list(range(1, 13)),
            episode_best_files=[{"ep": i} for i in range(1, 13)],
        )
        
        # Should pass with high evidence and good scores
        assert result, f"Fast-pass should be allowed at evidence level {evidence_level}"


# =============================================================================
# Property 20: Collision Risk Gate
# =============================================================================

class TestCollisionRiskGate:
    """
    **Feature: share-resolver-optimization, Property 20: Collision Risk Gate**
    **Validates: Requirements 15.2**
    
    For any query with collision_risky=True AND support_count < 2, auto-pick
    SHALL be blocked unless score >= 0.97 AND coverage >= 0.92.
    """
    
    @settings(max_examples=20)
    @given(
        title=collision_risky_title_strategy,
    )
    def test_collision_risky_detection(self, title: str):
        """
        **Feature: share-resolver-optimization, Property 20: Collision Risk Gate**
        **Validates: Requirements 15.2**
        
        Known collision-risky titles SHALL be detected as risky.
        """
        is_risky, token_count = _is_collision_risky(title)
        
        # All titles in collision_risky_title_strategy should be detected as risky
        assert is_risky, f"Title '{title}' should be detected as collision-risky"
        assert token_count >= 1, f"Title '{title}' should have at least 1 token"
    
    @settings(max_examples=20)
    @given(
        title=safe_title_strategy,
    )
    def test_safe_title_not_risky(self, title: str):
        """Safe titles with multiple unique words should not be collision-risky."""
        is_risky, token_count = _is_collision_risky(title)
        
        # Multi-word unique titles should not be risky
        # (unless they happen to contain collision tokens)
        if token_count > 3:
            assert not is_risky, f"Title '{title}' with {token_count} tokens should not be risky"
    
    @settings(max_examples=20)
    @given(
        token=st.sampled_from([t for t in _COLLISION_TOKENS if len(t) >= 2]),
    )
    def test_single_collision_token_is_risky(self, token: str):
        """Single collision token (length >= 2) should be detected as risky."""
        is_risky, token_count = _is_collision_risky(token)
        
        # Tokens with length >= 2 should be detected as risky
        assert is_risky, f"Single collision token '{token}' should be risky"
    
    @settings(max_examples=20)
    @given(
        prefix=st.text(
            alphabet=st.characters(whitelist_categories=("L",)),
            min_size=4,
            max_size=10,
        ),
        suffix=st.text(
            alphabet=st.characters(whitelist_categories=("L",)),
            min_size=4,
            max_size=10,
        ),
    )
    def test_long_unique_title_not_risky(self, prefix: str, suffix: str):
        """Long unique titles should not be collision-risky."""
        # Filter out titles that accidentally contain collision tokens
        assume(prefix.lower() not in _COLLISION_TOKENS)
        assume(suffix.lower() not in _COLLISION_TOKENS)
        assume(len(prefix) >= 4 and len(suffix) >= 4)
        
        title = f"{prefix} {suffix} Adventures"
        is_risky, token_count = _is_collision_risky(title)
        
        # Long unique titles should not be risky
        if token_count > 3:
            assert not is_risky, f"Long title '{title}' should not be risky"


# =============================================================================
# Episode-Aware Fast-Pass Tests
# =============================================================================

class TestEpisodeAwareFastpass:
    """Tests for episode-aware fast-pass logic."""
    
    @settings(max_examples=20)
    @given(
        evidence_level=st.integers(min_value=2, max_value=3),
    )
    def test_no_season_blocks_fastpass(self, evidence_level: int):
        """Fast-pass requires used_season to be set."""
        cands = [make_candidate(score=0.98, coverage=0.9, episode_score=0.6)]
        
        result = _episode_aware_fastpass(
            cands_all=cands,
            used_season=None,  # No season
            ev_level=evidence_level,
            count_mismatch=False,
            standard_rate=0.95,
            episode_set=list(range(1, 13)),
            episode_best_files=[{"ep": i} for i in range(1, 13)],
        )
        
        assert not result, "Fast-pass should be blocked without season"
    
    @settings(max_examples=20)
    @given(
        evidence_level=st.integers(min_value=2, max_value=3),
    )
    def test_count_mismatch_blocks_fastpass(self, evidence_level: int):
        """Fast-pass is blocked when count_mismatch is True."""
        cands = [make_candidate(score=0.98, coverage=0.9, episode_score=0.6)]
        
        result = _episode_aware_fastpass(
            cands_all=cands,
            used_season=1,
            ev_level=evidence_level,
            count_mismatch=True,  # Mismatch
            standard_rate=0.95,
            episode_set=list(range(1, 13)),
            episode_best_files=[{"ep": i} for i in range(1, 13)],
        )
        
        assert not result, "Fast-pass should be blocked with count mismatch"
    
    @settings(max_examples=20)
    @given(
        evidence_level=st.integers(min_value=2, max_value=3),
    )
    def test_movie_blocks_fastpass(self, evidence_level: int):
        """Fast-pass only works for TV content."""
        cands = [make_candidate(
            media_type="movie",  # Movie, not TV
            score=0.98,
            coverage=0.9,
            episode_score=0.6,
        )]
        
        result = _episode_aware_fastpass(
            cands_all=cands,
            used_season=1,
            ev_level=evidence_level,
            count_mismatch=False,
            standard_rate=0.95,
            episode_set=list(range(1, 13)),
            episode_best_files=[{"ep": i} for i in range(1, 13)],
        )
        
        assert not result, "Fast-pass should be blocked for movies"
    
    @settings(max_examples=20)
    @given(
        evidence_level=st.integers(min_value=2, max_value=3),
    )
    def test_empty_candidates_blocks_fastpass(self, evidence_level: int):
        """Fast-pass requires at least one candidate."""
        result = _episode_aware_fastpass(
            cands_all=[],  # Empty
            used_season=1,
            ev_level=evidence_level,
            count_mismatch=False,
            standard_rate=0.95,
            episode_set=list(range(1, 13)),
            episode_best_files=[{"ep": i} for i in range(1, 13)],
        )
        
        assert not result, "Fast-pass should be blocked with empty candidates"
    
    @settings(max_examples=20)
    @given(
        score=st.floats(
            min_value=DECIDE_FASTPASS_STRICT_MIN_SCORE,
            max_value=1.0,
            allow_nan=False,
        ),
        episode_score=st.floats(
            min_value=DECIDE_FASTPASS_STRICT_MIN_EPISODE_SCORE,
            max_value=1.0,
            allow_nan=False,
        ),
        coverage=st.floats(
            min_value=DECIDE_FASTPASS_STRICT_MIN_COVERAGE,
            max_value=1.0,
            allow_nan=False,
        ),
    )
    def test_strict_policy_passes(
        self, score: float, episode_score: float, coverage: float
    ):
        """Strict policy passes with high scores and sufficient gap."""
        # Create two candidates with gap >= 0.10
        cands = [
            make_candidate(
                score=score,
                coverage=coverage,
                episode_score=episode_score,
                fused_score=score,
            ),
            make_candidate(
                tmdb_id=99999,
                score=score - 0.15,
                coverage=coverage - 0.1,
                episode_score=episode_score - 0.1,
                fused_score=score - 0.15,
            ),
        ]
        
        result = _episode_aware_fastpass(
            cands_all=cands,
            used_season=1,
            ev_level=3,
            count_mismatch=False,
            standard_rate=0.5,  # Low standard rate, rely on strict policy
            episode_set=list(range(1, 13)),
            episode_best_files=[{"ep": i} for i in range(1, 13)],
        )
        
        assert result, "Strict policy should pass with high scores and gap"
    
    @settings(max_examples=20)
    @given(
        score=st.floats(
            min_value=DECIDE_FASTPASS_BATCH_MIN_SCORE,
            max_value=1.0,
            allow_nan=False,
        ),
        episode_score=st.floats(
            min_value=DECIDE_FASTPASS_BATCH_MIN_EPISODE_SCORE,
            max_value=1.0,
            allow_nan=False,
        ),
        coverage=st.floats(
            min_value=DECIDE_FASTPASS_BATCH_MIN_COVERAGE,
            max_value=1.0,
            allow_nan=False,
        ),
        standard_rate=st.floats(
            min_value=DECIDE_FASTPASS_BATCH_MIN_STANDARD_RATE,
            max_value=1.0,
            allow_nan=False,
        ),
    )
    def test_batch_policy_passes(
        self, score: float, episode_score: float, coverage: float, standard_rate: float
    ):
        """Batch-evidence policy passes with high standard rate and episode coverage."""
        # Create candidates with smaller gap (batch policy allows gap >= 0.06)
        cands = [
            make_candidate(
                score=score,
                coverage=coverage,
                episode_score=episode_score,
                fused_score=score,
            ),
            make_candidate(
                tmdb_id=99999,
                score=score - 0.08,  # Gap >= 0.06
                coverage=coverage - 0.1,
                episode_score=episode_score - 0.1,
                fused_score=score - 0.08,
            ),
        ]
        
        # Create episode set with >= 3 episodes and >= 75% coverage
        episode_set = list(range(1, 13))  # 12 episodes
        episode_best_files = [{"ep": i} for i in range(1, 10)]  # 9/12 = 75%
        
        result = _episode_aware_fastpass(
            cands_all=cands,
            used_season=1,
            ev_level=3,
            count_mismatch=False,
            standard_rate=standard_rate,
            episode_set=episode_set,
            episode_best_files=episode_best_files,
        )
        
        assert result, "Batch policy should pass with high standard rate and episode coverage"


# =============================================================================
# Coverage Extraction Tests
# =============================================================================

class TestCoverageExtraction:
    """Tests for coverage value extraction."""
    
    @settings(max_examples=20)
    @given(
        coverage=st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
    )
    def test_coverage_extraction(self, coverage: float):
        """Coverage is correctly extracted from candidate dict."""
        d = {"coverage": coverage}
        result = _get_coverage(d)
        
        assert abs(result - coverage) < 1e-9
    
    @settings(max_examples=20)
    @given(
        coverage=st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
    )
    def test_coverage_extraction_string(self, coverage: float):
        """Coverage is correctly extracted from string value."""
        d = {"coverage": str(coverage)}
        result = _get_coverage(d)
        
        assert abs(result - coverage) < 1e-6
    
    def test_coverage_extraction_none(self):
        """None coverage returns 0.0."""
        d = {"coverage": None}
        result = _get_coverage(d)
        
        assert result == 0.0
    
    def test_coverage_extraction_missing(self):
        """Missing coverage returns 0.0."""
        d = {}
        result = _get_coverage(d)
        
        assert result == 0.0
    
    def test_coverage_extraction_invalid(self):
        """Invalid coverage returns 0.0."""
        d = {"coverage": "invalid"}
        result = _get_coverage(d)
        
        assert result == 0.0
