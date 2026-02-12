"""Property-based tests for collision risk detection.

Tests for Requirements 9.1, 9.2, 9.3, 9.4 (Collision Risk Protection).
Uses hypothesis library with minimum 100 iterations per test.
"""
from __future__ import annotations

import re
from hypothesis import given, settings, assume, strategies as st

from application.usecases.share_resolver.scoring import compute_collision_risk
from application.usecases.share_resolver.constants import (
    COLLISION_WORDS_EN,
    COLLISION_WORDS_CJK,
    COLLISION_RISK_MIN_SCORE,
    COLLISION_RISK_MIN_COVERAGE,
)


# =============================================================================
# Strategies for generating test data
# =============================================================================

# Collision-prone English words
collision_words_en = st.sampled_from(list(COLLISION_WORDS_EN))

# Collision-prone CJK words
collision_words_cjk = st.sampled_from(list(COLLISION_WORDS_CJK))

# Safe English words (not in collision list)
safe_words_en = st.text(
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
    min_size=5,
    max_size=15,
).filter(lambda x: x.lower() not in COLLISION_WORDS_EN and len(x.strip()) >= 5)

# Long safe title
long_safe_title = st.builds(
    lambda w1, w2, w3: f"{w1} {w2} {w3}",
    w1=safe_words_en,
    w2=safe_words_en,
    w3=safe_words_en,
)


# =============================================================================
# Property 2: Collision Risk Protection
# Validates: Requirements 9.1, 9.4
# =============================================================================

@settings(max_examples=100)
@given(word=collision_words_en)
def test_property_2_collision_word_en_detected(word: str):
    """English collision words should be detected.
    
    Property: A title containing only a collision-prone English word
    should have collision_risky=True.
    """
    # Skip single-letter words as they won't be tokenized
    assume(len(word) >= 2)
    
    # Act
    result = compute_collision_risk(word)
    
    # Assert
    assert result["collision_risky"] is True, (
        f"Expected collision_risky=True for '{word}'"
    )
    # Only check matched_words for words that can be tokenized (2+ chars)
    if len(word) >= 2:
        assert word.lower() in [w.lower() for w in result["matched_words"]], (
            f"Expected '{word}' in matched_words, got {result['matched_words']}"
        )


@settings(max_examples=100)
@given(word=collision_words_cjk)
def test_property_2_collision_word_cjk_detected(word: str):
    """CJK collision words should be detected.
    
    Property: A title containing only a collision-prone CJK word
    should have collision_risky=True.
    """
    # Act
    result = compute_collision_risk(word)
    
    # Assert
    assert result["collision_risky"] is True, (
        f"Expected collision_risky=True for '{word}'"
    )
    assert word in result["matched_words"], (
        f"Expected '{word}' in matched_words, got {result['matched_words']}"
    )


@settings(max_examples=100)
@given(title=long_safe_title)
def test_property_2_long_safe_title_not_risky(title: str):
    """Long titles without collision words should not be risky.
    
    Property: A title with 3+ safe words should have collision_risky=False.
    """
    title = title.strip()
    assume(len(title) >= 15)  # Ensure it's actually long
    
    # Verify no collision words
    tokens = [w.lower() for w in re.findall(r"[A-Za-z]{2,}", title)]
    assume(not any(w in COLLISION_WORDS_EN for w in tokens))
    
    # Act
    result = compute_collision_risk(title)
    
    # Assert
    assert result["collision_risky"] is False, (
        f"Expected collision_risky=False for long safe title '{title}'"
    )
    assert result["token_count"] >= 3, (
        f"Expected token_count >= 3 for '{title}', got {result['token_count']}"
    )


@settings(max_examples=100)
@given(
    collision_word=collision_words_en,
    safe_word=safe_words_en,
)
def test_property_2_short_title_with_collision_word_is_risky(
    collision_word: str,
    safe_word: str,
):
    """Short titles with collision words should be risky.
    
    Property: A 2-word title containing a collision word should have
    collision_risky=True.
    """
    title = f"{collision_word} {safe_word}"
    
    # Act
    result = compute_collision_risk(title)
    
    # Assert
    assert result["is_short_title"] is True, (
        f"Expected is_short_title=True for '{title}'"
    )
    assert result["collision_risky"] is True, (
        f"Expected collision_risky=True for short title with collision word '{title}'"
    )


@settings(max_examples=100)
@given(word=collision_words_en)
def test_property_2_collision_risk_raises_thresholds(word: str):
    """Collision risk should raise auto-pick thresholds.
    
    Property: When collision_risky=True, min_score_threshold and
    min_coverage_threshold should be at the collision risk levels.
    """
    # Act
    result = compute_collision_risk(word)
    
    # Assert
    assert result["collision_risky"] is True
    assert result["min_score_threshold"] == COLLISION_RISK_MIN_SCORE, (
        f"Expected min_score_threshold={COLLISION_RISK_MIN_SCORE}, "
        f"got {result['min_score_threshold']}"
    )
    assert result["min_coverage_threshold"] == COLLISION_RISK_MIN_COVERAGE, (
        f"Expected min_coverage_threshold={COLLISION_RISK_MIN_COVERAGE}, "
        f"got {result['min_coverage_threshold']}"
    )


# =============================================================================
# Additional Properties for Edge Cases
# =============================================================================

@settings(max_examples=100)
@given(st.text(max_size=3))
def test_very_short_title_is_risky(title: str):
    """Very short titles (<=3 chars) should always be risky.
    
    Property: Any title with 3 or fewer characters should have collision_risky=True.
    """
    title = title.strip()
    assume(len(title) <= 3)
    
    # Act
    result = compute_collision_risk(title)
    
    # Assert
    assert result["collision_risky"] is True, (
        f"Expected collision_risky=True for very short title '{title}'"
    )


@settings(max_examples=100)
@given(st.just(""))
def test_empty_title_is_risky(title: str):
    """Empty titles should be risky.
    
    Property: An empty title should have collision_risky=True.
    """
    # Act
    result = compute_collision_risk(title)
    
    # Assert
    assert result["collision_risky"] is True
    assert result["token_count"] == 0
    assert result["is_short_title"] is True


@settings(max_examples=100)
@given(
    w1=safe_words_en,
    w2=safe_words_en,
)
def test_two_safe_words_is_short_but_not_risky(w1: str, w2: str):
    """Two safe words should be short but not collision risky.
    
    Property: A 2-word title without collision words should have
    is_short_title=True but collision_risky=False.
    """
    w1 = w1.strip()
    w2 = w2.strip()
    assume(len(w1) >= 5 and len(w2) >= 5)
    assume(w1.lower() not in COLLISION_WORDS_EN)
    assume(w2.lower() not in COLLISION_WORDS_EN)
    
    title = f"{w1} {w2}"
    
    # Act
    result = compute_collision_risk(title)
    
    # Assert
    assert result["is_short_title"] is True, (
        f"Expected is_short_title=True for 2-word title '{title}'"
    )
    assert result["collision_risky"] is False, (
        f"Expected collision_risky=False for safe 2-word title '{title}'"
    )
