"""Property-based tests for consensus scoring module.

Tests:
- Property 8: Support Weight Calculation (Requirement 7.4)
- Property 14: Fused Score Monotonicity (Requirement 7.5)
"""

from __future__ import annotations

import pytest
from hypothesis import given, strategies as st, settings, assume

from application.usecases.share_resolver.consensus_scoring import (
    compute_support_weight,
    apply_support_bonus,
    compute_top1_support,
    compute_evidence_fusion_bonus,
    merge_candidate_support,
    init_candidate_support,
    apply_fused_score_with_support,
)
from application.usecases.share_resolver.constants import (
    SUPPORT_MAIN_WEIGHT,
    SUPPORT_MSG_WEIGHT,
    SUPPORT_BONUS_THRESHOLD,
    SUPPORT_BONUS_VALUE,
)


# =============================================================================
# Strategies
# =============================================================================

hint_strategy = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "P")),
    min_size=1,
    max_size=50,
)

source_strategy = st.sampled_from(["main", "msg"])

hint_list_strategy = st.lists(hint_strategy, min_size=0, max_size=10, unique=True)

hint_sources_strategy = st.dictionaries(
    keys=hint_strategy,
    values=source_strategy,
    min_size=0,
    max_size=10,
)

score_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)

coverage_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)

support_weight_strategy = st.integers(min_value=0, max_value=20)

tmdb_id_strategy = st.integers(min_value=1, max_value=999999)

media_type_strategy = st.sampled_from(["tv", "movie"])


# =============================================================================
# Property 8: Support Weight Calculation (Requirement 7.4)
# =============================================================================

class TestSupportWeightCalculation:
    """Property 8: Main hints weight 2, message hints weight 1."""
    
    @settings(max_examples=100)
    @given(
        hints=hint_list_strategy,
        hint_sources=hint_sources_strategy,
    )
    def test_support_weight_formula(self, hints: list, hint_sources: dict):
        """Support weight = 2 * main_count + 1 * msg_count."""
        result = compute_support_weight(hint_sources, hints)
        
        # Count expected values
        expected_main = 0
        expected_msg = 0
        seen = set()
        
        for h in hints:
            if not h or h in seen:
                continue
            seen.add(h)
            if hint_sources.get(h) == "main":
                expected_main += 1
            else:
                expected_msg += 1
        
        expected_weight = expected_main * SUPPORT_MAIN_WEIGHT + expected_msg * SUPPORT_MSG_WEIGHT
        
        assert result["support_main"] == expected_main
        assert result["support_msg"] == expected_msg
        assert result["support_weight"] == expected_weight
        assert result["support_count"] == expected_main + expected_msg
    
    @settings(max_examples=100)
    @given(
        hints=hint_list_strategy,
    )
    def test_all_main_hints_double_weight(self, hints: list):
        """When all hints are main, weight = 2 * count."""
        assume(len(hints) > 0)
        
        hint_sources = {h: "main" for h in hints}
        result = compute_support_weight(hint_sources, hints)
        
        unique_hints = len(set(h for h in hints if h))
        assert result["support_weight"] == unique_hints * SUPPORT_MAIN_WEIGHT
    
    @settings(max_examples=100)
    @given(
        hints=hint_list_strategy,
    )
    def test_all_msg_hints_single_weight(self, hints: list):
        """When all hints are msg, weight = 1 * count."""
        assume(len(hints) > 0)
        
        hint_sources = {h: "msg" for h in hints}
        result = compute_support_weight(hint_sources, hints)
        
        unique_hints = len(set(h for h in hints if h))
        assert result["support_weight"] == unique_hints * SUPPORT_MSG_WEIGHT
    
    @settings(max_examples=100)
    @given(
        hints=hint_list_strategy,
        hint_sources=hint_sources_strategy,
    )
    def test_support_count_equals_unique_hints(self, hints: list, hint_sources: dict):
        """Support count equals number of unique non-empty hints."""
        result = compute_support_weight(hint_sources, hints)
        
        unique_hints = len(set(h for h in hints if h))
        assert result["support_count"] == unique_hints
    
    @settings(max_examples=100)
    @given(
        hints=hint_list_strategy,
        hint_sources=hint_sources_strategy,
    )
    def test_weight_bounds(self, hints: list, hint_sources: dict):
        """Weight is bounded by count * max_weight."""
        result = compute_support_weight(hint_sources, hints)
        
        count = result["support_count"]
        weight = result["support_weight"]
        
        # Weight should be between count (all msg) and 2*count (all main)
        assert weight >= count * SUPPORT_MSG_WEIGHT
        assert weight <= count * SUPPORT_MAIN_WEIGHT


# =============================================================================
# Property 14: Fused Score Monotonicity (Requirement 7.5)
# =============================================================================

class TestFusedScoreMonotonicity:
    """Property 14: Higher support weight leads to higher or equal fused score."""
    
    @settings(max_examples=100)
    @given(
        base_score=score_strategy,
        coverage=st.floats(min_value=0.55, max_value=1.0, allow_nan=False),
        weight1=support_weight_strategy,
        weight2=support_weight_strategy,
    )
    def test_support_bonus_monotonic(
        self, base_score: float, coverage: float, weight1: int, weight2: int
    ):
        """Higher support weight gives higher or equal bonus."""
        score1 = apply_support_bonus(base_score, weight1, coverage)
        score2 = apply_support_bonus(base_score, weight2, coverage)
        
        if weight2 >= weight1:
            assert score2 >= score1 - 1e-9  # Allow floating point tolerance
    
    @settings(max_examples=100)
    @given(
        base_score=score_strategy,
        coverage=st.floats(min_value=0.55, max_value=1.0, allow_nan=False),
        support_weight=st.integers(min_value=SUPPORT_BONUS_THRESHOLD, max_value=20),
    )
    def test_support_bonus_applied_above_threshold(
        self, base_score: float, coverage: float, support_weight: int
    ):
        """Bonus is applied when support_weight >= threshold."""
        result = apply_support_bonus(base_score, support_weight, coverage)
        
        expected = min(1.0, base_score + SUPPORT_BONUS_VALUE)
        assert abs(result - expected) < 1e-9
    
    @settings(max_examples=100)
    @given(
        base_score=score_strategy,
        coverage=st.floats(min_value=0.55, max_value=1.0, allow_nan=False),
        support_weight=st.integers(min_value=0, max_value=SUPPORT_BONUS_THRESHOLD - 1),
    )
    def test_no_bonus_below_threshold(
        self, base_score: float, coverage: float, support_weight: int
    ):
        """No bonus when support_weight < threshold."""
        result = apply_support_bonus(base_score, support_weight, coverage)
        
        assert abs(result - base_score) < 1e-9
    
    @settings(max_examples=100)
    @given(
        base_score=score_strategy,
        coverage=st.floats(min_value=0.0, max_value=0.54, allow_nan=False),
        support_weight=st.integers(min_value=SUPPORT_BONUS_THRESHOLD, max_value=20),
    )
    def test_no_bonus_low_coverage(
        self, base_score: float, coverage: float, support_weight: int
    ):
        """No bonus when coverage is below minimum."""
        result = apply_support_bonus(base_score, support_weight, coverage)
        
        assert abs(result - base_score) < 1e-9
    
    @settings(max_examples=100)
    @given(
        base_score=score_strategy,
        support_weight=support_weight_strategy,
        coverage=coverage_strategy,
    )
    def test_fused_score_capped_at_one(
        self, base_score: float, support_weight: int, coverage: float
    ):
        """Fused score is always capped at 1.0."""
        result = apply_support_bonus(base_score, support_weight, coverage)
        
        assert result <= 1.0
        assert result >= 0.0


# =============================================================================
# Additional Properties: Evidence Fusion
# =============================================================================

class TestEvidenceFusion:
    """Tests for evidence voting fusion bonus."""
    
    @settings(max_examples=100)
    @given(
        base_score=score_strategy,
        coverage=st.floats(min_value=0.55, max_value=1.0, allow_nan=False),
        top1_weight=support_weight_strategy,
        support_weight=support_weight_strategy,
    )
    def test_fusion_bonus_non_negative(
        self, base_score: float, coverage: float, top1_weight: int, support_weight: int
    ):
        """Fusion bonus is always non-negative."""
        bonus = compute_evidence_fusion_bonus(
            base_score, coverage, top1_weight, support_weight
        )
        
        assert bonus >= 0.0
    
    @settings(max_examples=100)
    @given(
        base_score=score_strategy,
        coverage=st.floats(min_value=0.0, max_value=0.54, allow_nan=False),
        top1_weight=support_weight_strategy,
        support_weight=support_weight_strategy,
    )
    def test_no_fusion_bonus_low_coverage(
        self, base_score: float, coverage: float, top1_weight: int, support_weight: int
    ):
        """No fusion bonus when coverage is below minimum."""
        bonus = compute_evidence_fusion_bonus(
            base_score, coverage, top1_weight, support_weight
        )
        
        assert bonus == 0.0
    
    @settings(max_examples=100)
    @given(
        coverage=st.floats(min_value=0.55, max_value=1.0, allow_nan=False),
        top1_weight1=support_weight_strategy,
        top1_weight2=support_weight_strategy,
    )
    def test_fusion_bonus_monotonic_in_top1(
        self, coverage: float, top1_weight1: int, top1_weight2: int
    ):
        """Higher top1 weight gives higher or equal bonus."""
        bonus1 = compute_evidence_fusion_bonus(0.5, coverage, top1_weight1, top1_weight1)
        bonus2 = compute_evidence_fusion_bonus(0.5, coverage, top1_weight2, top1_weight2)
        
        if top1_weight2 >= top1_weight1:
            assert bonus2 >= bonus1 - 1e-9


# =============================================================================
# Additional Properties: Candidate Support Initialization
# =============================================================================

class TestCandidateSupportInit:
    """Tests for candidate support initialization and merging."""
    
    @settings(max_examples=100)
    @given(
        hint=hint_strategy,
        source=source_strategy,
    )
    def test_init_candidate_support_fields(self, hint: str, source: str):
        """Init creates all required support fields."""
        assume(hint)
        
        candidate = {"tmdb_id": 123, "score": 0.8}
        hint_sources = {hint: source}
        
        result = init_candidate_support(candidate, hint, hint_sources)
        
        assert "_hint" in result
        assert "_hints" in result
        assert "_support_count" in result
        assert "_support_weight" in result
        assert "_support_main" in result
        assert "_support_msg" in result
        
        assert result["_hint"] == hint
        assert result["_hints"] == [hint]
        assert result["_support_count"] == 1
    
    @settings(max_examples=100)
    @given(
        hint=hint_strategy,
    )
    def test_init_main_hint_weight(self, hint: str):
        """Main hint gets weight 2."""
        assume(hint)
        
        candidate = {"tmdb_id": 123}
        hint_sources = {hint: "main"}
        
        result = init_candidate_support(candidate, hint, hint_sources)
        
        assert result["_support_weight"] == SUPPORT_MAIN_WEIGHT
        assert result["_support_main"] == 1
        assert result["_support_msg"] == 0
    
    @settings(max_examples=100)
    @given(
        hint=hint_strategy,
    )
    def test_init_msg_hint_weight(self, hint: str):
        """Message hint gets weight 1."""
        assume(hint)
        
        candidate = {"tmdb_id": 123}
        hint_sources = {hint: "msg"}
        
        result = init_candidate_support(candidate, hint, hint_sources)
        
        assert result["_support_weight"] == SUPPORT_MSG_WEIGHT
        assert result["_support_main"] == 0
        assert result["_support_msg"] == 1
    
    @settings(max_examples=100)
    @given(
        hints=st.lists(hint_strategy, min_size=2, max_size=5, unique=True),
        sources=st.lists(source_strategy, min_size=2, max_size=5),
    )
    def test_merge_accumulates_support(self, hints: list, sources: list):
        """Merging hints accumulates support correctly."""
        assume(all(h for h in hints))
        
        hint_sources = {h: s for h, s in zip(hints, sources)}
        
        # Initialize with first hint
        candidate = init_candidate_support(
            {"tmdb_id": 123}, hints[0], hint_sources
        )
        
        # Merge remaining hints
        for h in hints[1:]:
            merge_candidate_support(candidate, h, hint_sources)
        
        # Verify counts
        assert candidate["_support_count"] == len(hints)
        assert len(candidate["_hints"]) == len(hints)
        
        # Verify weight
        expected_weight = sum(
            SUPPORT_MAIN_WEIGHT if hint_sources.get(h) == "main" else SUPPORT_MSG_WEIGHT
            for h in hints
        )
        assert candidate["_support_weight"] == expected_weight
    
    @settings(max_examples=100)
    @given(
        hint=hint_strategy,
        source=source_strategy,
    )
    def test_merge_duplicate_hint_no_change(self, hint: str, source: str):
        """Merging same hint twice doesn't double count."""
        assume(hint)
        
        hint_sources = {hint: source}
        candidate = init_candidate_support({"tmdb_id": 123}, hint, hint_sources)
        
        initial_count = candidate["_support_count"]
        initial_weight = candidate["_support_weight"]
        
        # Merge same hint again
        merge_candidate_support(candidate, hint, hint_sources)
        
        assert candidate["_support_count"] == initial_count
        assert candidate["_support_weight"] == initial_weight
