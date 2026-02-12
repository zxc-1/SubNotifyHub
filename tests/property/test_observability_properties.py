"""Property-based tests for observability module.

Tests:
- Decision trace management
- Stage metrics tracking
- Score adjustment logging
- Debug response building
"""

from __future__ import annotations

import time
from hypothesis import given, strategies as st, settings, assume

from application.usecases.share_resolver.observability import (
    StageMetrics,
    ScoreAdjustment,
    DecisionTrace,
    CandidateScoreBreakdown,
    build_debug_response,
    extract_score_breakdown,
)


# =============================================================================
# Strategies
# =============================================================================

stage_name_strategy = st.text(min_size=1, max_size=50, alphabet=st.characters(
    whitelist_categories=('L', 'N'),
    whitelist_characters='_-'
))

score_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)
tmdb_id_strategy = st.integers(min_value=1, max_value=9999999)
year_strategy = st.integers(min_value=1900, max_value=2030)


# =============================================================================
# StageMetrics Properties
# =============================================================================

class TestStageMetrics:
    """Tests for StageMetrics."""
    
    @settings(max_examples=100)
    @given(stage_name=stage_name_strategy)
    def test_duration_non_negative(self, stage_name: str):
        """
        **Feature: tmdb-recognition-optimization, Property: Duration Non-Negative**
        **Validates: Requirements 14.1**
        
        Stage duration SHALL always be non-negative.
        """
        metrics = StageMetrics(stage_name=stage_name)
        time.sleep(0.001)  # Small delay
        
        assert metrics.duration_ms >= 0
    
    @settings(max_examples=100)
    @given(stage_name=stage_name_strategy)
    def test_complete_sets_end_time(self, stage_name: str):
        """Completing a stage SHALL set end_time."""
        metrics = StageMetrics(stage_name=stage_name)
        assert metrics.end_time is None
        
        metrics.complete()
        
        assert metrics.end_time is not None
        assert metrics.end_time >= metrics.start_time
    
    @settings(max_examples=100)
    @given(
        stage_name=stage_name_strategy,
        metric_value=st.integers(min_value=0, max_value=1000),
    )
    def test_complete_stores_metrics(self, stage_name: str, metric_value: int):
        """Completing with metrics SHALL store them."""
        metrics = StageMetrics(stage_name=stage_name)
        
        metrics.complete(count=metric_value)
        
        assert metrics.metrics.get("count") == metric_value
    
    @settings(max_examples=100)
    @given(stage_name=stage_name_strategy)
    def test_to_dict_contains_required_fields(self, stage_name: str):
        """to_dict SHALL contain stage name and duration."""
        metrics = StageMetrics(stage_name=stage_name)
        metrics.complete()
        
        d = metrics.to_dict()
        
        assert "stage" in d
        assert "duration_ms" in d
        assert d["stage"] == stage_name


# =============================================================================
# ScoreAdjustment Properties
# =============================================================================

class TestScoreAdjustment:
    """Tests for ScoreAdjustment."""
    
    @settings(max_examples=100)
    @given(
        before=score_strategy,
        after=score_strategy,
    )
    def test_delta_calculation(self, before: float, after: float):
        """
        **Feature: tmdb-recognition-optimization, Property: Delta Calculation**
        **Validates: Requirements 14.4**
        
        Delta SHALL equal after minus before.
        """
        adj = ScoreAdjustment(
            field="test",
            before=before,
            after=after,
            reason="test",
        )
        
        expected_delta = after - before
        assert abs(adj.delta - expected_delta) < 1e-9
    
    @settings(max_examples=100)
    @given(
        before=score_strategy,
        after=score_strategy,
        tmdb_id=tmdb_id_strategy,
    )
    def test_to_dict_contains_all_fields(self, before: float, after: float, tmdb_id: int):
        """to_dict SHALL contain all adjustment fields."""
        adj = ScoreAdjustment(
            field="fused_score",
            before=before,
            after=after,
            reason="year_affinity",
            tmdb_id=tmdb_id,
        )
        
        d = adj.to_dict()
        
        assert "field" in d
        assert "before" in d
        assert "after" in d
        assert "delta" in d
        assert "reason" in d
        assert "tmdb_id" in d


# =============================================================================
# DecisionTrace Properties
# =============================================================================

class TestDecisionTrace:
    """Tests for DecisionTrace."""
    
    @settings(max_examples=100)
    @given(entries=st.lists(st.text(min_size=1, max_size=30), min_size=0, max_size=20))
    def test_append_preserves_order(self, entries: list):
        """
        **Feature: tmdb-recognition-optimization, Property: Trace Order**
        **Validates: Requirements 14.2**
        
        Appended entries SHALL be preserved in order.
        """
        trace = DecisionTrace()
        
        for entry in entries:
            trace.append(entry)
        
        assert trace.stages == entries
    
    @settings(max_examples=100)
    @given(gate_names=st.lists(st.text(min_size=1, max_size=20), min_size=1, max_size=10))
    def test_gates_blocked_tracked(self, gate_names: list):
        """
        **Feature: tmdb-recognition-optimization, Property: Gates Tracked**
        **Validates: Requirements 14.3**
        
        Blocked gates SHALL be tracked separately.
        """
        trace = DecisionTrace()
        
        for gate in gate_names:
            trace.add_gate_blocked(gate)
        
        assert trace.gates_blocked == gate_names
    
    @settings(max_examples=100)
    @given(
        before=score_strategy,
        after=score_strategy,
    )
    def test_score_adjustments_recorded(self, before: float, after: float):
        """
        **Feature: tmdb-recognition-optimization, Property: Adjustments Recorded**
        **Validates: Requirements 14.4**
        
        Score adjustments SHALL be recorded with before/after values.
        """
        trace = DecisionTrace()
        
        trace.add_score_adjustment(
            field="fused_score",
            before=before,
            after=after,
            reason="test",
        )
        
        adjustments = trace.score_adjustments
        assert len(adjustments) == 1
        assert adjustments[0]["before"] == round(before, 4)
        assert adjustments[0]["after"] == round(after, 4)
    
    @settings(max_examples=100)
    @given(stage_names=st.lists(stage_name_strategy, min_size=1, max_size=5))
    def test_stage_timing_tracked(self, stage_names: list):
        """Stage timing SHALL be tracked for all stages."""
        trace = DecisionTrace()
        
        for name in stage_names:
            trace.start_stage(name)
            time.sleep(0.001)
            trace.complete_stage()
        
        timing = trace.timing
        
        # All stages should have timing
        for name in stage_names:
            assert name in timing
            assert timing[name] >= 0
    
    def test_to_list_backward_compatible(self):
        """to_list SHALL return stages for backward compatibility."""
        trace = DecisionTrace()
        trace.append("start")
        trace.append("pre:cache")
        
        result = trace.to_list()
        
        assert result == ["start", "pre:cache"]
    
    def test_to_dict_contains_all_sections(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Complete Dict**
        **Validates: Requirements 14.2**
        
        to_dict SHALL contain stages, gates_blocked, score_adjustments, and timing.
        """
        trace = DecisionTrace()
        trace.append("start")
        trace.add_gate_blocked("collision_risky")
        trace.add_score_adjustment("score", 0.8, 0.85, "bonus")
        trace.start_stage("test")
        trace.complete_stage()
        
        d = trace.to_dict()
        
        assert "stages" in d
        assert "gates_blocked" in d
        assert "score_adjustments" in d
        assert "timing" in d



# =============================================================================
# CandidateScoreBreakdown Properties
# =============================================================================

class TestCandidateScoreBreakdown:
    """Tests for CandidateScoreBreakdown."""
    
    @settings(max_examples=100)
    @given(
        tmdb_id=tmdb_id_strategy,
        title_similarity=score_strategy,
        coverage=score_strategy,
    )
    def test_to_dict_contains_scores(self, tmdb_id: int, title_similarity: float, coverage: float):
        """to_dict SHALL contain all score components."""
        breakdown = CandidateScoreBreakdown(
            tmdb_id=tmdb_id,
            media_type="movie",
            title="Test Movie",
            year=2024,
            title_similarity=title_similarity,
            coverage=coverage,
        )
        
        d = breakdown.to_dict()
        
        assert "tmdb_id" in d
        assert "scores" in d
        assert "adjustments" in d
        assert "support" in d
        assert d["scores"]["title_similarity"] == round(title_similarity, 4)
        assert d["scores"]["coverage"] == round(coverage, 4)


# =============================================================================
# Debug Response Properties
# =============================================================================

class TestDebugResponse:
    """Tests for debug response building."""
    
    def test_debug_response_contains_required_sections(self):
        """
        **Feature: tmdb-recognition-optimization, Property 22: Debug Mode Completeness**
        **Validates: Requirements 14.5**
        
        Debug response SHALL contain hint_pack, candidates, decision_trace, and timing.
        """
        trace = DecisionTrace()
        trace.append("start")
        trace.start_stage("test")
        trace.complete_stage()
        
        hint_pack = {
            "hints_main": ["test"],
            "hints_msg": [],
            "hints_extra": [],
            "hints2": ["test"],
            "q_title": "Test",
            "q_year": 2024,
            "tvish": False,
            "evidence_level": 3,
        }
        
        cands = [
            {
                "tmdb_id": 12345,
                "media_type": "movie",
                "title": "Test Movie",
                "year": 2024,
                "score": 0.95,
                "coverage": 0.85,
                "_fused_score": 0.92,
            }
        ]
        
        response = build_debug_response(
            cands_all=cands,
            decision_trace=trace,
            hint_pack=hint_pack,
        )
        
        assert response.get("debug") is True
        assert "hint_pack" in response
        assert "candidates" in response
        assert "decision_trace" in response
        assert "timing" in response
        assert "result" in response
    
    @settings(max_examples=50)
    @given(
        num_candidates=st.integers(min_value=0, max_value=30),
    )
    def test_debug_response_limits_candidates(self, num_candidates: int):
        """Debug response SHALL limit candidates to top 20."""
        trace = DecisionTrace()
        
        cands = [
            {
                "tmdb_id": i,
                "media_type": "movie",
                "title": f"Movie {i}",
                "score": 0.9 - i * 0.01,
            }
            for i in range(num_candidates)
        ]
        
        response = build_debug_response(
            cands_all=cands,
            decision_trace=trace,
            hint_pack={},
        )
        
        assert len(response["candidates"]) <= 20


# =============================================================================
# Extract Score Breakdown Properties
# =============================================================================

class TestExtractScoreBreakdown:
    """Tests for extract_score_breakdown."""
    
    @settings(max_examples=100)
    @given(
        tmdb_id=tmdb_id_strategy,
        score=score_strategy,
        coverage=score_strategy,
    )
    def test_extracts_basic_fields(self, tmdb_id: int, score: float, coverage: float):
        """extract_score_breakdown SHALL extract basic fields from candidate dict."""
        cand = {
            "tmdb_id": tmdb_id,
            "media_type": "tv",
            "title": "Test Show",
            "year": 2024,
            "score": score,
            "coverage": coverage,
        }
        
        breakdown = extract_score_breakdown(cand)
        
        assert breakdown.tmdb_id == tmdb_id
        assert breakdown.media_type == "tv"
        assert breakdown.title == "Test Show"
        assert breakdown.title_similarity == score
        assert breakdown.coverage == coverage
    
    def test_extracts_adjustment_fields(self):
        """extract_score_breakdown SHALL extract adjustment fields."""
        cand = {
            "tmdb_id": 12345,
            "media_type": "movie",
            "title": "Test",
            "score": 0.9,
            "coverage": 0.8,
            "_year_affinity": 0.03,
            "_episode_score": 0.5,
            "_support_bonus": 0.03,
            "_fused_score": 0.95,
            "_support_count": 2,
            "_support_main": 1,
        }
        
        breakdown = extract_score_breakdown(cand)
        
        assert breakdown.year_affinity == 0.03
        assert breakdown.episode_score == 0.5
        assert breakdown.support_bonus == 0.03
        assert breakdown.fused_score == 0.95
        assert breakdown.support_count == 2
        assert breakdown.support_main == 1
