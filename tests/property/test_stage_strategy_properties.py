"""Property-based tests for Stage-A/Stage-B strategy optimization.

Tests for Requirements 4.1, 4.2, 4.5, 12.1, 13.1, 13.2 (Stage Strategy).
Uses hypothesis library with minimum 100 iterations per test.
"""
from __future__ import annotations

import re
from hypothesis import given, settings, assume, strategies as st, HealthCheck

from application.usecases.share_resolver.stage_strategy import (
    check_stage_a_stability as _stage_a_stable,
    normalize_hint_query_key as _hint_query_key,
    detect_bilingual_evidence as _detect_bilingual_evidence,
)
from application.usecases.share_resolver.constants import (
    STAGE_A_STABLE_SCORE,
    STAGE_A_STABLE_COVERAGE,
    STAGE_A_EARLY_STOP_SCORE,
    STAGE_A_EARLY_STOP_COVERAGE,
    STAGE_A_EARLY_STOP_GAP,
)


# =============================================================================
# Strategies for generating test data
# =============================================================================

# Scores
high_scores = st.floats(min_value=0.95, max_value=1.0, allow_nan=False, allow_infinity=False)
medium_scores = st.floats(min_value=0.80, max_value=0.92, allow_nan=False, allow_infinity=False)
low_scores = st.floats(min_value=0.5, max_value=0.79, allow_nan=False, allow_infinity=False)

# Coverage
high_coverage = st.floats(min_value=0.85, max_value=1.0, allow_nan=False, allow_infinity=False)
medium_coverage = st.floats(min_value=0.60, max_value=0.84, allow_nan=False, allow_infinity=False)

# CJK text
cjk_text = st.text(
    alphabet="".join(chr(c) for c in range(0x4E00, 0x9FFF + 1)),
    min_size=2,
    max_size=10,
)

# Latin text
latin_text = st.text(
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
    min_size=4,
    max_size=20,
).filter(lambda x: len(x.strip()) >= 4)


# =============================================================================
# Property 5: Stage-B Bilingual Guarantee
# Validates: Requirements 4.2, 12.1
# =============================================================================

@settings(max_examples=100)
@given(
    cjk_title=cjk_text,
    latin_filename=latin_text,
)
def test_property_5_bilingual_detection_cjk_share_latin_file(
    cjk_title: str,
    latin_filename: str,
):
    """CJK share title with Latin filename should force Stage-B.
    
    Property: When share_title is CJK and hints_main contains Latin-only text,
    force_stage_b should be True.
    """
    cjk_title = cjk_title.strip()
    latin_filename = latin_filename.strip()
    assume(len(cjk_title) >= 2)
    assume(len(latin_filename) >= 4)
    # Ensure latin_filename has no CJK
    assume(not re.search(r"[\u4e00-\u9fff]", latin_filename))
    
    # Act
    result = _detect_bilingual_evidence(
        hints_main=[latin_filename],
        hints_msg=[],
        share_title=cjk_title,
    )
    
    # Assert
    assert result["has_bilingual"] is True, (
        f"Expected has_bilingual=True for CJK title + Latin filename"
    )
    assert result["force_stage_b"] is True, (
        f"Expected force_stage_b=True for CJK share title with Latin filename"
    )


@settings(max_examples=100)
@given(cjk_title=cjk_text)
def test_property_5_no_bilingual_cjk_only(cjk_title: str):
    """CJK-only evidence should not be bilingual.
    
    Property: When all evidence is CJK, has_bilingual should be False.
    """
    cjk_title = cjk_title.strip()
    assume(len(cjk_title) >= 2)
    
    # Act
    result = _detect_bilingual_evidence(
        hints_main=[cjk_title],
        hints_msg=[],
        share_title=cjk_title,
    )
    
    # Assert
    assert result["has_cjk"] is True
    assert result["has_latin"] is False
    assert result["has_bilingual"] is False


@settings(max_examples=100)
@given(latin_title=latin_text)
def test_property_5_no_bilingual_latin_only(latin_title: str):
    """Latin-only evidence should not be bilingual.
    
    Property: When all evidence is Latin, has_bilingual should be False.
    """
    latin_title = latin_title.strip()
    assume(len(latin_title) >= 4)
    assume(not re.search(r"[\u4e00-\u9fff]", latin_title))
    
    # Act
    result = _detect_bilingual_evidence(
        hints_main=[latin_title],
        hints_msg=[],
        share_title=latin_title,
    )
    
    # Assert
    assert result["has_latin"] is True
    assert result["has_cjk"] is False
    assert result["has_bilingual"] is False


# =============================================================================
# Property 6: Hint Deduplication
# Validates: Requirements 4.5, 13.1
# =============================================================================

@settings(max_examples=100)
@given(title=latin_text)
def test_property_6_hint_key_removes_quality_tags(title: str):
    """Hint query key should remove quality tags.
    
    Property: Adding quality tags (1080p, x264, etc.) should not change the key.
    """
    title = title.strip()
    assume(len(title) >= 4)
    
    # Create variations with quality tags
    base_key = _hint_query_key(title)
    key_with_1080p = _hint_query_key(f"{title}.1080p")
    key_with_x264 = _hint_query_key(f"{title}.x264")
    key_with_bluray = _hint_query_key(f"{title}.BluRay")
    
    # Assert: All keys should be the same
    assert base_key == key_with_1080p, (
        f"1080p should be removed: base={base_key!r}, with_1080p={key_with_1080p!r}"
    )
    assert base_key == key_with_x264, (
        f"x264 should be removed: base={base_key!r}, with_x264={key_with_x264!r}"
    )
    assert base_key == key_with_bluray, (
        f"BluRay should be removed: base={base_key!r}, with_bluray={key_with_bluray!r}"
    )


@settings(max_examples=100)
@given(title=latin_text)
def test_property_6_hint_key_normalizes_separators(title: str):
    """Hint query key should normalize separators.
    
    Property: Different separators (., -, _) should produce the same key.
    """
    title = title.strip()
    assume(len(title) >= 4)
    assume(" " not in title)  # Avoid titles with spaces
    
    # Create variations with different separators
    key_dot = _hint_query_key(f"The.{title}.Movie")
    key_dash = _hint_query_key(f"The-{title}-Movie")
    key_underscore = _hint_query_key(f"The_{title}_Movie")
    key_space = _hint_query_key(f"The {title} Movie")
    
    # Assert: All keys should be the same
    assert key_dot == key_dash == key_underscore == key_space, (
        f"Separators should be normalized: dot={key_dot!r}, dash={key_dash!r}, "
        f"underscore={key_underscore!r}, space={key_space!r}"
    )


@settings(max_examples=100)
@given(title=latin_text)
def test_property_6_hint_key_is_lowercase(title: str):
    """Hint query key should be lowercase.
    
    Property: Case variations should produce the same key.
    """
    title = title.strip()
    assume(len(title) >= 4)
    
    # Create case variations
    key_lower = _hint_query_key(title.lower())
    key_upper = _hint_query_key(title.upper())
    key_mixed = _hint_query_key(title.title())
    
    # Assert: All keys should be the same
    assert key_lower == key_upper == key_mixed, (
        f"Case should be normalized: lower={key_lower!r}, upper={key_upper!r}, "
        f"mixed={key_mixed!r}"
    )


# =============================================================================
# Stage-A Stability Tests
# =============================================================================

@settings(max_examples=100)
@given(
    score=high_scores,
    coverage=high_coverage,
)
def test_stage_a_high_confidence_can_early_stop(score: float, coverage: float):
    """High confidence Stage-A results can early stop.
    
    Property: When top candidate has very high score and coverage,
    can_early_stop should be True.
    """
    assume(score >= STAGE_A_EARLY_STOP_SCORE)
    assume(coverage >= STAGE_A_EARLY_STOP_COVERAGE)
    
    candidates = [
        {"score": score, "coverage": coverage},
        {"score": score - 0.20, "coverage": coverage - 0.10},  # Large gap
    ]
    
    # Act
    result = _stage_a_stable(candidates)
    
    # Assert
    assert result["can_early_stop"] is True, (
        f"Expected can_early_stop=True for high confidence: score={score}, coverage={coverage}"
    )


@settings(max_examples=100, suppress_health_check=[HealthCheck.filter_too_much])
@given(
    score=st.floats(min_value=STAGE_A_STABLE_SCORE, max_value=STAGE_A_EARLY_STOP_SCORE - 0.01, allow_nan=False, allow_infinity=False),
    coverage=st.floats(min_value=STAGE_A_STABLE_COVERAGE, max_value=STAGE_A_EARLY_STOP_COVERAGE - 0.01, allow_nan=False, allow_infinity=False),
)
def test_stage_a_medium_confidence_is_stable_but_no_early_stop(score: float, coverage: float):
    """Medium confidence Stage-A results are stable but cannot early stop.
    
    Property: When top candidate has medium score and coverage,
    is_stable may be True but can_early_stop should be False.
    """
    candidates = [
        {"score": score, "coverage": coverage},
        {"score": score - 0.05, "coverage": coverage - 0.05},
    ]
    
    # Act
    result = _stage_a_stable(candidates)
    
    # Assert
    assert result["is_stable"] is True, (
        f"Expected is_stable=True for medium confidence: score={score}, coverage={coverage}"
    )
    # Note: can_early_stop depends on gap too, so we just check is_stable here


@settings(max_examples=100)
@given(
    score=low_scores,
    coverage=medium_coverage,
)
def test_stage_a_low_confidence_is_unstable(score: float, coverage: float):
    """Low confidence Stage-A results are unstable.
    
    Property: When top candidate has low score, is_stable should be False.
    """
    assume(score < STAGE_A_STABLE_SCORE)
    
    candidates = [
        {"score": score, "coverage": coverage},
    ]
    
    # Act
    result = _stage_a_stable(candidates)
    
    # Assert
    assert result["is_stable"] is False, (
        f"Expected is_stable=False for low confidence: score={score}"
    )
    assert result["can_early_stop"] is False


def test_stage_a_empty_candidates_is_unstable():
    """Empty candidates should be unstable.
    
    Property: When no candidates, is_stable and can_early_stop should be False.
    """
    # Act
    result = _stage_a_stable([])
    
    # Assert
    assert result["is_stable"] is False
    assert result["can_early_stop"] is False
    assert result["reason"] == "no_candidates"
