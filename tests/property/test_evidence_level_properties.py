"""Property-based tests for evidence level module.

Tests:
- Property 10: Count Mismatch Downgrade (Requirement 15.2)
"""

from __future__ import annotations

import pytest
from hypothesis import given, strategies as st, settings, assume

from application.usecases.share_resolver.evidence_level import (
    EvidenceLevel,
    detect_count_mismatch,
    downgrade_evidence_level,
    compute_evidence_level,
    should_block_autopick_by_evidence,
    format_evidence_level_desc,
)


# =============================================================================
# Strategies
# =============================================================================

count_strategy = st.integers(min_value=1, max_value=1000)

evidence_level_strategy = st.integers(min_value=0, max_value=3)

score_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)

standard_rate_strategy = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


# =============================================================================
# Property 10: Count Mismatch Downgrade (Requirement 15.2)
# =============================================================================

class TestCountMismatchDowngrade:
    """Property 10: Count mismatch downgrades evidence level."""
    
    @settings(max_examples=100)
    @given(
        current_level=st.integers(min_value=2, max_value=3),
    )
    def test_count_mismatch_downgrades_level(self, current_level: int):
        """
        **Feature: tmdb-recognition-optimization, Property 10: Count Mismatch Downgrade**
        **Validates: Requirements 15.2**
        
        When count_mismatch is True, evidence_level SHALL be downgraded by 1.
        """
        new_level, reason = downgrade_evidence_level(current_level, count_mismatch=True)
        
        assert new_level == current_level - 1
        assert reason is not None
        assert "count_mismatch" in reason
    
    @settings(max_examples=100)
    @given(
        current_level=evidence_level_strategy,
    )
    def test_no_mismatch_no_downgrade(self, current_level: int):
        """No downgrade when count_mismatch is False."""
        new_level, reason = downgrade_evidence_level(current_level, count_mismatch=False)
        
        assert new_level == current_level
        assert reason is None
    
    @settings(max_examples=100)
    @given(
        current_level=st.integers(min_value=0, max_value=1),
    )
    def test_downgrade_not_below_l1(self, current_level: int):
        """
        **Feature: tmdb-recognition-optimization, Property 10b: Minimum Level**
        **Validates: Requirements 15.2**
        
        Evidence level SHALL NOT be downgraded below L1.
        """
        new_level, reason = downgrade_evidence_level(current_level, count_mismatch=True)
        
        assert new_level >= 1


# =============================================================================
# Count Mismatch Detection Tests
# =============================================================================

class TestCountMismatchDetection:
    """Tests for count mismatch detection."""
    
    @settings(max_examples=100)
    @given(
        count=count_strategy,
    )
    def test_no_mismatch_when_equal(self, count: int):
        """No mismatch when reported equals actual."""
        is_mismatch, details = detect_count_mismatch(count, count)
        
        assert not is_mismatch
        assert details["difference"] == 0
    
    @settings(max_examples=100)
    @given(
        reported=count_strategy,
        actual=count_strategy,
    )
    def test_mismatch_detection_symmetric(self, reported: int, actual: int):
        """Mismatch detection is symmetric."""
        is_mismatch1, _ = detect_count_mismatch(reported, actual)
        is_mismatch2, _ = detect_count_mismatch(actual, reported)
        
        assert is_mismatch1 == is_mismatch2
    
    @settings(max_examples=100)
    @given(
        base_count=st.integers(min_value=20, max_value=100),
        diff_ratio=st.floats(min_value=0.15, max_value=0.5, allow_nan=False),
    )
    def test_large_diff_is_mismatch(self, base_count: int, diff_ratio: float):
        """Large difference is detected as mismatch."""
        # Use ceiling to ensure diff is at least the intended ratio
        import math
        diff = max(1, math.ceil(base_count * diff_ratio))
        actual = base_count + diff
        
        # Verify actual ratio exceeds tolerance before asserting
        actual_ratio = diff / max(base_count, actual)
        assume(actual_ratio > 0.1)  # Only test when ratio actually exceeds tolerance
        
        is_mismatch, details = detect_count_mismatch(base_count, actual)
        
        # With default 10% tolerance, >10% diff should be mismatch
        assert is_mismatch
    
    @settings(max_examples=100)
    @given(
        base_count=st.integers(min_value=10, max_value=100),
        diff_ratio=st.floats(min_value=0.0, max_value=0.08, allow_nan=False),
    )
    def test_small_diff_not_mismatch(self, base_count: int, diff_ratio: float):
        """Small difference within tolerance is not mismatch."""
        diff = int(base_count * diff_ratio)
        actual = base_count + diff
        
        is_mismatch, details = detect_count_mismatch(base_count, actual)
        
        # With default 10% tolerance, <10% diff should not be mismatch
        assert not is_mismatch


# =============================================================================
# Evidence Level Computation Tests
# =============================================================================

class TestEvidenceLevelComputation:
    """Tests for evidence level computation."""
    
    @settings(max_examples=100)
    @given(
        video_count=st.integers(min_value=3, max_value=50),
        standard_rate=st.floats(min_value=0.85, max_value=1.0, allow_nan=False),
    )
    def test_strong_evidence_l3(self, video_count: int, standard_rate: float):
        """Strong evidence with episode patterns gets L3."""
        level, desc = compute_evidence_level(
            has_video_samples=True,
            video_sample_count=video_count,
            standard_rate=standard_rate,
            has_episode_pattern=True,
            count_mismatch=False,
        )
        
        assert level == EvidenceLevel.L3_STRONG
        assert "strong" in desc
    
    @settings(max_examples=100)
    @given(
        video_count=st.integers(min_value=2, max_value=50),
        standard_rate=st.floats(min_value=0.0, max_value=0.84, allow_nan=False),
    )
    def test_medium_evidence_l2(self, video_count: int, standard_rate: float):
        """Medium evidence without strong patterns gets L2."""
        level, desc = compute_evidence_level(
            has_video_samples=True,
            video_sample_count=video_count,
            standard_rate=standard_rate,
            has_episode_pattern=False,
            count_mismatch=False,
        )
        
        assert level == EvidenceLevel.L2_MEDIUM
        assert "medium" in desc
    
    @settings(max_examples=100)
    @given(
        standard_rate=standard_rate_strategy,
    )
    def test_no_samples_l1(self, standard_rate: float):
        """No video samples gets L1."""
        level, desc = compute_evidence_level(
            has_video_samples=False,
            video_sample_count=0,
            standard_rate=standard_rate,
            has_episode_pattern=False,
            count_mismatch=False,
        )
        
        assert level == EvidenceLevel.L1_WEAK
        assert "no_video_samples" in desc
    
    @settings(max_examples=100)
    @given(
        video_count=st.integers(min_value=3, max_value=50),
        standard_rate=st.floats(min_value=0.85, max_value=1.0, allow_nan=False),
    )
    def test_count_mismatch_downgrades(self, video_count: int, standard_rate: float):
        """Count mismatch downgrades L3 to L2."""
        level, desc = compute_evidence_level(
            has_video_samples=True,
            video_sample_count=video_count,
            standard_rate=standard_rate,
            has_episode_pattern=True,
            count_mismatch=True,
        )
        
        assert level == EvidenceLevel.L2_MEDIUM
        assert "count_mismatch" in desc
    
    @settings(max_examples=100)
    @given(
        video_count=st.integers(min_value=0, max_value=50),
        standard_rate=standard_rate_strategy,
    )
    def test_api_unavailable_l0(self, video_count: int, standard_rate: float):
        """API unavailable gets L0."""
        level, desc = compute_evidence_level(
            has_video_samples=True,
            video_sample_count=video_count,
            standard_rate=standard_rate,
            has_episode_pattern=True,
            count_mismatch=False,
            api_available=False,
        )
        
        assert level == EvidenceLevel.L0_UNAVAILABLE
        assert "unavailable" in desc


# =============================================================================
# Auto-pick Blocking Tests
# =============================================================================

class TestAutopickBlocking:
    """Tests for auto-pick blocking by evidence."""
    
    @settings(max_examples=100)
    @given(
        evidence_level=st.integers(min_value=0, max_value=1),
        score=score_strategy,
    )
    def test_low_evidence_blocks(self, evidence_level: int, score: float):
        """Low evidence level blocks auto-pick."""
        should_block, reason = should_block_autopick_by_evidence(
            evidence_level, score
        )
        
        assert should_block
        assert f"L{evidence_level}" in (reason or "")
    
    @settings(max_examples=100)
    @given(
        evidence_level=st.integers(min_value=2, max_value=3),
        score=st.floats(min_value=0.92, max_value=1.0, allow_nan=False),
    )
    def test_high_evidence_high_score_passes(self, evidence_level: int, score: float):
        """High evidence with high score passes."""
        should_block, reason = should_block_autopick_by_evidence(
            evidence_level, score, count_mismatch=True
        )
        
        assert not should_block
    
    @settings(max_examples=100)
    @given(
        evidence_level=st.integers(min_value=2, max_value=3),
        score=st.floats(min_value=0.0, max_value=0.91, allow_nan=False),
    )
    def test_count_mismatch_low_score_blocks(self, evidence_level: int, score: float):
        """Count mismatch with low score blocks auto-pick."""
        should_block, reason = should_block_autopick_by_evidence(
            evidence_level, score, count_mismatch=True
        )
        
        assert should_block
        assert "count_mismatch" in (reason or "")


# =============================================================================
# Format Tests
# =============================================================================

class TestFormatting:
    """Tests for evidence level formatting."""
    
    @settings(max_examples=100)
    @given(
        level=evidence_level_strategy,
    )
    def test_format_contains_level(self, level: int):
        """Format contains level number."""
        desc = format_evidence_level_desc(level)
        
        assert f"L{level}" in desc
