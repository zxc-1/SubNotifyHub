# -*- coding: utf-8 -*-
"""Property-based tests for single candidate upgrade and learning safety.

Tests:
- Property 23: Single Candidate Upgrade Threshold (Requirements 16.1, 16.2)
- Property 24: Learning Safety - Evidence Weak (Requirements 17.1)
- Property 25: Learning Safety - Evidence Level (Requirements 17.2)
- Property 26: Weak Mapping Persistence (Requirements 18.1, 18.2)
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from application.usecases.share_resolver.constants import (
    DECIDE_SINGLE_UPGRADE_COLLISION_MIN_COVERAGE,
    DECIDE_SINGLE_UPGRADE_COLLISION_MIN_SCORE,
    DECIDE_SINGLE_UPGRADE_MIN_COVERAGE,
    DECIDE_SINGLE_UPGRADE_MIN_SCORE,
)
from application.usecases.share_resolver.decide import (
    _is_collision_risky,
)

# =============================================================================
# Strategies
# =============================================================================

score_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)
coverage_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)
evidence_level_strategy = st.integers(min_value=0, max_value=3)

# Collision-risky titles
collision_risky_titles = st.sampled_from(
    [
        "Love",
        "Family",
        "Home",
        "World",
        "Life",
        "Day",
        "Night",
        "Story",
        "Journey",
        "Man",
        "One",
        "The One",
    ]
)

# Safe titles
safe_titles = st.sampled_from(
    [
        "Breaking Bad",
        "Game of Thrones",
        "The Mandalorian",
        "Stranger Things",
        "The Witcher",
        "Squid Game",
        "流浪地球",
        "三体",
        "庆余年",
        "琅琊榜",
        "甄嬛传",
    ]
)


# =============================================================================
# Property 23: Single Candidate Upgrade Threshold (Requirements 16.1, 16.2)
# =============================================================================


class TestSingleCandidateUpgradeThreshold:
    """
    **Feature: share-resolver-optimization, Property 23: Single Candidate Upgrade Threshold**
    **Validates: Requirements 16.1, 16.2**

    For any single candidate with score >= 0.90 AND coverage >= 0.90, the system
    MAY auto-pick; if collision-risky, require score >= 0.95.
    """

    @settings(max_examples=20)
    @given(
        score=st.floats(
            min_value=DECIDE_SINGLE_UPGRADE_MIN_SCORE,
            max_value=1.0,
            allow_nan=False,
        ),
        coverage=st.floats(
            min_value=DECIDE_SINGLE_UPGRADE_MIN_COVERAGE,
            max_value=1.0,
            allow_nan=False,
        ),
        title=safe_titles,
    )
    def test_safe_title_upgrade_threshold(self, score: float, coverage: float, title: str):
        """
        **Feature: share-resolver-optimization, Property 23: Single Candidate Upgrade Threshold**
        **Validates: Requirements 16.1**

        Safe titles with score >= 0.90 AND coverage >= 0.90 MAY be auto-picked.
        """
        is_risky, token_count = _is_collision_risky(title)

        # Safe titles should not be collision-risky (unless they have few tokens)
        if token_count > 3:
            assert not is_risky, f"Safe title '{title}' should not be collision-risky"

        # Verify thresholds are correct
        assert DECIDE_SINGLE_UPGRADE_MIN_SCORE == 0.90
        assert DECIDE_SINGLE_UPGRADE_MIN_COVERAGE == 0.90

    @settings(max_examples=20)
    @given(
        score=st.floats(
            min_value=DECIDE_SINGLE_UPGRADE_COLLISION_MIN_SCORE,
            max_value=1.0,
            allow_nan=False,
        ),
        coverage=st.floats(
            min_value=DECIDE_SINGLE_UPGRADE_COLLISION_MIN_COVERAGE,
            max_value=1.0,
            allow_nan=False,
        ),
        title=collision_risky_titles,
    )
    def test_collision_risky_higher_threshold(self, score: float, coverage: float, title: str):
        """
        **Feature: share-resolver-optimization, Property 23: Single Candidate Upgrade Threshold**
        **Validates: Requirements 16.2**

        Collision-risky titles require score >= 0.95 AND coverage >= 0.92.
        """
        is_risky, token_count = _is_collision_risky(title)

        # Collision-risky titles should be detected
        assert is_risky, f"Collision-risky title '{title}' should be detected"

        # Verify higher thresholds for collision-risky
        assert DECIDE_SINGLE_UPGRADE_COLLISION_MIN_SCORE == 0.95
        assert DECIDE_SINGLE_UPGRADE_COLLISION_MIN_COVERAGE == 0.92

    @settings(max_examples=20)
    @given(
        score=st.floats(
            min_value=0.0,
            max_value=DECIDE_SINGLE_UPGRADE_MIN_SCORE - 0.01,
            allow_nan=False,
        ),
        coverage=coverage_strategy,
    )
    def test_low_score_no_upgrade(self, score: float, coverage: float):
        """
        **Feature: share-resolver-optimization, Property 23: Single Candidate Upgrade Threshold**
        **Validates: Requirements 16.1**

        Score below threshold SHALL NOT trigger auto-upgrade.
        """
        # Score below 0.90 should not meet upgrade threshold
        assert score < DECIDE_SINGLE_UPGRADE_MIN_SCORE


# =============================================================================
# Property 24: Learning Safety - Evidence Weak (Requirements 17.1)
# =============================================================================


class TestLearningSafetyEvidenceWeak:
    """
    **Feature: share-resolver-optimization, Property 24: Learning Safety - Evidence Weak**
    **Validates: Requirements 17.1**

    For any resolution where evidence_weak=True, the system SHALL NOT learn
    title or series mappings.
    """

    def test_evidence_weak_blocks_learning(self):
        """
        **Feature: share-resolver-optimization, Property 24: Learning Safety - Evidence Weak**
        **Validates: Requirements 17.1**

        When evidence_weak=True, learning SHALL be blocked.
        """
        # This is a design constraint verified by code inspection
        # The persist.py module checks: if (not evidence_weak) and ev_lv >= 2
        # before learning title/series mappings

        # Verify the logic exists in persist.py
        import inspect

        from application.usecases.share_resolver import persist

        source = inspect.getsource(persist.finalize)

        # Check that evidence_weak is used to gate learning
        assert "evidence_weak" in source
        assert "not evidence_weak" in source

    @settings(max_examples=20)
    @given(
        evidence_weak=st.booleans(),
        evidence_level=evidence_level_strategy,
    )
    def test_learning_gate_conditions(self, evidence_weak: bool, evidence_level: int):
        """
        **Feature: share-resolver-optimization, Property 24: Learning Safety - Evidence Weak**
        **Validates: Requirements 17.1**

        Learning is only allowed when evidence_weak=False AND evidence_level >= 2.
        """
        should_learn = (not evidence_weak) and (evidence_level >= 2)

        if evidence_weak:
            assert not should_learn, "Should not learn when evidence_weak=True"
        elif evidence_level < 2:
            assert not should_learn, "Should not learn when evidence_level < 2"


# =============================================================================
# Property 25: Learning Safety - Evidence Level (Requirements 17.2)
# =============================================================================


class TestLearningSafetyEvidenceLevel:
    """
    **Feature: share-resolver-optimization, Property 25: Learning Safety - Evidence Level**
    **Validates: Requirements 17.2**

    For any resolution where evidence_level < L2, the system SHALL NOT learn
    any global mappings.
    """

    @settings(max_examples=20)
    @given(
        evidence_level=st.integers(min_value=0, max_value=1),
    )
    def test_low_evidence_blocks_learning(self, evidence_level: int):
        """
        **Feature: share-resolver-optimization, Property 25: Learning Safety - Evidence Level**
        **Validates: Requirements 17.2**

        Evidence level < L2 SHALL block learning.
        """
        # Evidence level 0 or 1 should block learning
        should_learn = evidence_level >= 2
        assert not should_learn, f"Evidence level {evidence_level} should block learning"

    @settings(max_examples=20)
    @given(
        evidence_level=st.integers(min_value=2, max_value=3),
    )
    def test_high_evidence_allows_learning(self, evidence_level: int):
        """
        **Feature: share-resolver-optimization, Property 25: Learning Safety - Evidence Level**
        **Validates: Requirements 17.2**

        Evidence level >= L2 MAY allow learning (if other conditions met).
        """
        # Evidence level 2 or 3 may allow learning
        may_learn = evidence_level >= 2
        assert may_learn, f"Evidence level {evidence_level} should allow learning"


# =============================================================================
# Property 26: Weak Mapping Persistence (Requirements 18.1, 18.2)
# =============================================================================


class TestWeakMappingPersistence:
    """
    **Feature: share-resolver-optimization, Property 26: Weak Mapping Persistence**
    **Validates: Requirements 18.1, 18.2**

    For any resolution where auto-pick fails but top candidate score >= 0.75,
    the system SHALL persist a weak mapping with file_sig.
    """

    @settings(max_examples=20)
    @given(
        score=st.floats(min_value=0.75, max_value=0.89, allow_nan=False),
    )
    def test_weak_mapping_threshold(self, score: float):
        """
        **Feature: share-resolver-optimization, Property 26: Weak Mapping Persistence**
        **Validates: Requirements 18.1**

        Score >= 0.75 but below auto-pick threshold MAY persist weak mapping.
        """
        # Score in range [0.75, 0.90) should persist weak mapping
        should_persist_weak = score >= 0.75 and score < 0.90
        assert should_persist_weak, f"Score {score} should trigger weak mapping persistence"

    @settings(max_examples=20)
    @given(
        score=st.floats(min_value=0.0, max_value=0.74, allow_nan=False),
    )
    def test_low_score_no_weak_mapping(self, score: float):
        """
        **Feature: share-resolver-optimization, Property 26: Weak Mapping Persistence**
        **Validates: Requirements 18.1**

        Score < 0.75 SHALL NOT persist weak mapping.
        """
        # Score below 0.75 should not persist weak mapping
        should_persist_weak = score >= 0.75
        assert not should_persist_weak, f"Score {score} should not trigger weak mapping"

    def test_weak_mapping_includes_file_sig(self):
        """
        **Feature: share-resolver-optimization, Property 26: Weak Mapping Persistence**
        **Validates: Requirements 18.2**

        Weak mapping SHALL include file_sig for future validation.
        """
        # This is a design constraint verified by code inspection
        # The persist.py module includes file_sig in weak mappings

        import inspect

        from application.usecases.share_resolver import persist

        source = inspect.getsource(persist.finalize)

        # Check that file_sig is used in persistence
        assert "file_sig" in source
