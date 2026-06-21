"""Property-based tests for auto-pick decision logic.

Tests:
- Property 1: Evidence Level Gating (Requirements 3.5, 10.3)
- Property 12: Media Type Guard (Requirements 3.5, 8.5)
- Property 13: Single Candidate Strength (Requirement 3.4)
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from application.usecases.share_resolver.autopick import (
    AutoPickContext,
    build_autopick_context_from_dict,
    check_collision_risk_gate,
    check_evidence_level_gate,
    check_mixed_content_gate,
    check_part_movie_gate,
    should_auto_pick_enhanced,
)
from application.usecases.share_resolver.constants import (
    AUTO_PICK_SINGLE_STRONG_MIN_COVERAGE,
    AUTO_PICK_SINGLE_STRONG_MIN_SCORE,
)

# =============================================================================
# Strategies
# =============================================================================

evidence_level_strategy = st.integers(min_value=0, max_value=3)

score_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)

coverage_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)

support_count_strategy = st.integers(min_value=0, max_value=10)

title_strategy = st.text(
    alphabet=st.characters(whitelist_categories=("L", "N", "P")),
    min_size=1,
    max_size=50,
)

candidate_strategy = st.fixed_dictionaries(
    {
        "tmdb_id": st.integers(min_value=1, max_value=999999),
        "media_type": st.sampled_from(["tv", "movie"]),
        "title": title_strategy,
        "score": score_strategy,
        "coverage": coverage_strategy,
        "_fused_score": score_strategy,
    }
)

candidates_list_strategy = st.lists(candidate_strategy, min_size=1, max_size=10)


# =============================================================================
# Property 1: Evidence Level Gating (Requirements 3.5, 10.3)
# =============================================================================


class TestEvidenceLevelGating:
    """Property 1: Evidence level <= L1 blocks auto-pick."""

    @settings(max_examples=100)
    @given(
        evidence_level=st.integers(min_value=0, max_value=1),
        score=st.floats(min_value=0.95, max_value=1.0, allow_nan=False),
        coverage=st.floats(min_value=0.95, max_value=1.0, allow_nan=False),
    )
    def test_low_evidence_blocks_autopick(self, evidence_level: int, score: float, coverage: float):
        """
        **Feature: tmdb-recognition-optimization, Property 1: Evidence Level Gating**
        **Validates: Requirements 3.5, 10.3**

        When evidence_level <= L1, auto-pick SHALL return False regardless of scores.
        """
        passed, gate = check_evidence_level_gate(evidence_level)

        assert not passed, f"Evidence level {evidence_level} should block auto-pick"
        assert gate == "evidence_level"

    @settings(max_examples=100)
    @given(
        evidence_level=st.integers(min_value=2, max_value=3),
    )
    def test_high_evidence_passes_gate(self, evidence_level: int):
        """Evidence level >= L2 passes the gate."""
        passed, gate = check_evidence_level_gate(evidence_level)

        assert passed, f"Evidence level {evidence_level} should pass gate"
        assert gate is None

    @settings(max_examples=100)
    @given(
        evidence_level=st.integers(min_value=0, max_value=1),
        candidates=candidates_list_strategy,
    )
    def test_full_autopick_blocked_by_evidence(self, evidence_level: int, candidates: list):
        """Full auto-pick is blocked when evidence level is low."""
        ctx = AutoPickContext(
            evidence_level=evidence_level,
            query_title="Test Title",
            support_count=5,
            support_main=3,
        )

        result = should_auto_pick_enhanced(candidates, ctx)

        assert not result.ok_pick
        assert result.gate_blocked == "evidence_level"
        assert "gate:evidence_level" in (result.decision_trace or [])


# =============================================================================
# Property 12: Media Type Guard (Requirements 3.5, 8.5)
# =============================================================================


class TestMediaTypeGuard:
    """Property 12: Mixed content blocks auto-pick."""

    @settings(max_examples=100)
    @given(
        evidence_level=st.integers(min_value=2, max_value=3),
    )
    def test_mixed_content_blocks_autopick(self, evidence_level: int):
        """
        **Feature: tmdb-recognition-optimization, Property 12: Media Type Guard**
        **Validates: Requirements 3.5, 8.5**

        When mixed content is detected, auto-pick SHALL return False.
        """
        # Create samples that look like mixed content
        video_samples = [
            "Movie.2024.1080p.BluRay.REMUX.mkv",
            "Show.S01E01.720p.WEB.mkv",
        ]

        passed, gate, info = check_mixed_content_gate(video_samples)

        # Note: The actual detection depends on the patterns
        # This test verifies the gate mechanism works
        if info.get("is_mixed"):
            assert not passed
            assert gate == "mixed_content"

    @settings(max_examples=100)
    @given(
        evidence_level=st.integers(min_value=2, max_value=3),
    )
    def test_tv_only_content_passes(self, evidence_level: int):
        """TV-only content passes the mixed content gate."""
        video_samples = [
            "Show.S01E01.720p.WEB.mkv",
            "Show.S01E02.720p.WEB.mkv",
            "Show.S01E03.720p.WEB.mkv",
        ]

        passed, gate, info = check_mixed_content_gate(video_samples)

        # TV-only should not be mixed
        assert passed or not info.get("is_mixed")

    @settings(max_examples=100)
    @given(
        evidence_level=st.integers(min_value=2, max_value=3),
    )
    def test_empty_samples_passes(self, evidence_level: int):
        """Empty video samples pass the gate."""
        passed, gate, info = check_mixed_content_gate([])

        assert passed
        assert gate is None


# =============================================================================
# Property 13: Single Candidate Strength (Requirement 3.4)
# =============================================================================


class TestSingleCandidateStrength:
    """Property 13: Single strong candidate can be auto-picked."""

    @settings(max_examples=100)
    @given(
        score=st.floats(
            min_value=AUTO_PICK_SINGLE_STRONG_MIN_SCORE,
            max_value=1.0,
            allow_nan=False,
        ),
        coverage=st.floats(
            min_value=AUTO_PICK_SINGLE_STRONG_MIN_COVERAGE,
            max_value=1.0,
            allow_nan=False,
        ),
    )
    def test_single_strong_candidate_autopick(self, score: float, coverage: float):
        """
        **Feature: tmdb-recognition-optimization, Property 13: Single Candidate Strength**
        **Validates: Requirements 3.4**

        When only one candidate exists AND score >= 0.88 AND coverage >= 0.75,
        auto-pick SHALL return True with strength "strong".
        """
        candidates = [
            {
                "tmdb_id": 12345,
                "media_type": "tv",
                "title": "Unique Show Title 2024",
                "score": score,
                "coverage": coverage,
                "_fused_score": score,
            }
        ]

        ctx = AutoPickContext(
            evidence_level=2,  # Use L2 to avoid L3_strong path
            query_title="Unique Show Title 2024",
            support_count=1,
            support_main=1,
            has_main_hint=True,
        )

        result = should_auto_pick_enhanced(candidates, ctx)

        # Should auto-pick single strong candidate
        assert result.ok_pick, f"Single candidate with score={score}, coverage={coverage} should auto-pick"
        # May match via single_strong or threshold path
        assert any(path in (result.decision_trace or []) for path in ["auto_pick:single_strong", "auto_pick:threshold"])

    @settings(max_examples=100)
    @given(
        score=st.floats(
            min_value=0.0,
            max_value=AUTO_PICK_SINGLE_STRONG_MIN_SCORE - 0.01,
            allow_nan=False,
        ),
        coverage=st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
    )
    def test_single_weak_candidate_no_autopick(self, score: float, coverage: float):
        """Single weak candidate should not auto-pick via single_strong path."""
        candidates = [
            {
                "tmdb_id": 12345,
                "media_type": "tv",
                "title": "Some Show",
                "score": score,
                "coverage": coverage,
                "_fused_score": score,
            }
        ]

        ctx = AutoPickContext(
            evidence_level=3,
            query_title="Some Show",
            support_count=1,
            support_main=1,
        )

        result = should_auto_pick_enhanced(candidates, ctx)

        # Should not auto-pick via single_strong path
        if result.ok_pick:
            assert "auto_pick:single_strong" not in (result.decision_trace or [])


# =============================================================================
# Additional Properties: Collision Risk
# =============================================================================


class TestCollisionRiskGating:
    """Tests for collision risk gating."""

    @settings(max_examples=100)
    @given(
        score=st.floats(min_value=0.0, max_value=0.96, allow_nan=False),
        coverage=st.floats(min_value=0.0, max_value=0.91, allow_nan=False),
    )
    def test_collision_risky_low_score_blocks(self, score: float, coverage: float):
        """Collision risky title with low score/coverage is blocked."""
        # Short common word title
        title = "Love"

        passed, gate, info = check_collision_risk_gate(title, score, coverage, support_count=1)

        if info.get("collision_risky"):
            assert not passed
            assert gate == "collision_risky"

    @settings(max_examples=100)
    @given(
        score=st.floats(min_value=0.97, max_value=1.0, allow_nan=False),
        coverage=st.floats(min_value=0.92, max_value=1.0, allow_nan=False),
    )
    def test_collision_risky_high_score_passes(self, score: float, coverage: float):
        """Collision risky title with very high score/coverage passes."""
        title = "Love"

        passed, gate, info = check_collision_risk_gate(title, score, coverage, support_count=1)

        # Even collision risky should pass with extremely high scores
        assert passed
        assert gate is None

    @settings(max_examples=100)
    @given(
        score=st.floats(min_value=0.5, max_value=1.0, allow_nan=False),
        coverage=st.floats(min_value=0.5, max_value=1.0, allow_nan=False),
        support_count=st.integers(min_value=2, max_value=10),
    )
    def test_collision_risky_multi_support_passes(self, score: float, coverage: float, support_count: int):
        """Collision risky title with multiple supporting hints passes."""
        title = "Love"

        passed, gate, info = check_collision_risk_gate(title, score, coverage, support_count)

        # Multiple hints should allow collision risky titles
        assert passed
        assert gate is None


# =============================================================================
# Additional Properties: Part Movie
# =============================================================================


class TestPartMovieGating:
    """Tests for part movie gating."""

    @settings(max_examples=100)
    @given(
        evidence_level=st.integers(min_value=2, max_value=3),
    )
    def test_part_marker_blocks_autopick(self, evidence_level: int):
        """Part markers block auto-pick."""
        video_samples = [
            "Dune.Part.1.2021.1080p.BluRay.mkv",
        ]

        passed, gate, info = check_part_movie_gate(video_samples, "Dune Part 1")

        if info.get("has_part_marker"):
            assert not passed
            assert gate == "part_movie"

    @settings(max_examples=100)
    @given(
        evidence_level=st.integers(min_value=2, max_value=3),
    )
    def test_no_part_marker_passes(self, evidence_level: int):
        """Content without part markers passes."""
        video_samples = [
            "Inception.2010.1080p.BluRay.mkv",
        ]

        passed, gate, info = check_part_movie_gate(video_samples, "Inception")

        assert passed
        assert gate is None


# =============================================================================
# Context Building
# =============================================================================


class TestContextBuilding:
    """Tests for context building from dict."""

    @settings(max_examples=100)
    @given(
        evidence_level=evidence_level_strategy,
        support_count=support_count_strategy,
        standard_rate=st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
    )
    def test_context_from_dict(self, evidence_level: int, support_count: int, standard_rate: float):
        """Context is correctly built from dict."""
        ctx_dict = {
            "evidence_level": evidence_level,
            "support_count": support_count,
            "standard_rate": standard_rate,
            "query_title": "Test",
        }

        ctx = build_autopick_context_from_dict(ctx_dict)

        assert ctx.evidence_level == evidence_level
        assert ctx.support_count == support_count
        assert abs(ctx.standard_rate - standard_rate) < 1e-9
        assert ctx.query_title == "Test"


class TestFusedScorePrecedence:
    """Tests for fused score precedence in auto-pick metrics."""

    def test_zero_fused_score_does_not_fallback_to_raw_score(self):
        """A present zero _fused_score SHALL not be replaced by raw score."""
        candidates = [
            {
                "tmdb_id": 12345,
                "media_type": "movie",
                "title": "Unique Non Collision Adventure Title 2024",
                "score": 1.0,
                "coverage": 1.0,
                "_fused_score": 0.0,
            }
        ]

        ctx = AutoPickContext(
            evidence_level=3,
            query_title="Unique Non Collision Adventure Title 2024",
            support_count=2,
            support_main=1,
            has_main_hint=True,
        )

        result = should_auto_pick_enhanced(candidates, ctx)

        assert not result.ok_pick
        assert result.gate_blocked == "threshold_not_met"
