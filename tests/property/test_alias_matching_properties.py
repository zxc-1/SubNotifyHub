"""Property-based tests for alias matching functions.

Tests for Requirements 12.2, 12.5 (Alias & Translation Handling).
Uses hypothesis library with minimum 100 iterations per test.
"""

from __future__ import annotations

from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from application.usecases.share_resolver.alias_matching import (
    _simple_similarity,
    compute_alias_similarity,
    has_cjk_text,
    has_latin_text,
    weight_cjk_share_title,
)

# =============================================================================
# Strategies for generating test data
# =============================================================================

# Latin text (English-like)
latin_words = st.sampled_from(
    [
        "The",
        "Movie",
        "Show",
        "Season",
        "Episode",
        "Part",
        "Series",
        "Love",
        "Life",
        "Story",
        "World",
        "Time",
        "Day",
        "Night",
        "Breaking",
        "Bad",
        "Game",
        "Thrones",
        "Walking",
        "Dead",
        "Stranger",
        "Things",
        "House",
        "Dragon",
        "Ring",
        "Power",
    ]
)

latin_titles = st.lists(latin_words, min_size=1, max_size=5).map(lambda ws: " ".join(ws))

# CJK text (Chinese-like)
cjk_chars = st.sampled_from(
    [
        "爱",
        "情",
        "故",
        "事",
        "人",
        "生",
        "世",
        "界",
        "时",
        "间",
        "青",
        "年",
        "春",
        "天",
        "夏",
        "秋",
        "冬",
        "日",
        "月",
        "星",
        "龙",
        "凤",
        "虎",
        "狼",
        "鹰",
        "熊",
        "猫",
        "狗",
        "鱼",
        "鸟",
        "红",
        "蓝",
        "绿",
        "黄",
        "白",
        "黑",
        "金",
        "银",
        "铜",
        "铁",
    ]
)

cjk_titles = st.lists(cjk_chars, min_size=2, max_size=6).map(lambda cs: "".join(cs))

# Mixed titles
mixed_titles = st.one_of(latin_titles, cjk_titles)

# Alternative titles lists
alt_titles_lists = st.lists(mixed_titles, min_size=0, max_size=5)


# =============================================================================
# Property 20: Alias Similarity Monotonicity
# For any candidate, compute_alias_similarity() with alternative_titles
# SHALL return a value >= the similarity without alternative_titles.
# Validates: Requirements 12.2
# =============================================================================


@given(
    query=mixed_titles,
    candidate_title=mixed_titles,
    alternative_titles=alt_titles_lists,
)
@settings(max_examples=100, suppress_health_check=[HealthCheck.too_slow])
def test_alias_similarity_monotonicity(
    query: str,
    candidate_title: str,
    alternative_titles: list,
):
    """
    **Feature: tmdb-recognition-optimization, Property 20: Alias Similarity Monotonicity**
    **Validates: Requirements 12.2**

    Adding alternative titles should never decrease similarity.
    """
    # Similarity without alternatives
    sim_without = compute_alias_similarity(query, candidate_title, [])

    # Similarity with alternatives
    sim_with = compute_alias_similarity(query, candidate_title, alternative_titles)

    # Monotonicity: with alternatives >= without alternatives
    assert sim_with >= sim_without, (
        f"Alias similarity decreased: {sim_without} -> {sim_with} for query='{query}', candidate='{candidate_title}', alts={alternative_titles}"
    )


@given(
    query=mixed_titles,
    candidate_title=mixed_titles,
)
@settings(max_examples=100)
def test_alias_similarity_with_exact_match_in_alts(
    query: str,
    candidate_title: str,
):
    """
    **Feature: tmdb-recognition-optimization, Property 20b: Exact Match in Alternatives**
    **Validates: Requirements 12.2**

    If query is in alternative_titles, similarity should be 1.0.
    """
    assume(query.strip())  # Non-empty query

    # Add query as an alternative
    alternative_titles = [candidate_title, query]

    sim = compute_alias_similarity(query, candidate_title, alternative_titles)

    # Should be 1.0 (exact match)
    assert sim == 1.0, f"Expected 1.0 for exact match, got {sim}"


@given(
    query=mixed_titles,
)
@settings(max_examples=100)
def test_alias_similarity_self_match(query: str):
    """
    **Feature: tmdb-recognition-optimization, Property 20c: Self Match**
    **Validates: Requirements 12.2**

    Similarity of query with itself should be 1.0.
    """
    assume(query.strip())  # Non-empty query

    sim = compute_alias_similarity(query, query, [])

    assert sim == 1.0, f"Expected 1.0 for self match, got {sim}"


# =============================================================================
# Property 21: CJK Share Title Weight
# When share_title is CJK AND filename is Latin, weight should increase.
# Validates: Requirements 12.5
# =============================================================================


@given(
    cjk_title=cjk_titles,
    latin_filename=latin_titles,
    base_weight=st.floats(min_value=0.5, max_value=2.0, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=100)
def test_cjk_share_title_weight_boost(
    cjk_title: str,
    latin_filename: str,
    base_weight: float,
):
    """
    **Feature: tmdb-recognition-optimization, Property 21: CJK Share Title Weight**
    **Validates: Requirements 12.5**

    CJK share_title with Latin filename should get weight boost.
    """
    assume(has_cjk_text(cjk_title))
    assume(has_latin_text(latin_filename))
    assume(not has_latin_text(cjk_title))  # Pure CJK
    assume(not has_cjk_text(latin_filename))  # Pure Latin

    new_weight = weight_cjk_share_title(cjk_title, latin_filename, base_weight)

    # Weight should increase
    assert new_weight > base_weight, f"Expected weight boost for CJK/Latin mismatch: {base_weight} -> {new_weight}"


@given(
    latin_title=latin_titles,
    latin_filename=latin_titles,
    base_weight=st.floats(min_value=0.5, max_value=2.0, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=100)
def test_latin_share_title_no_boost(
    latin_title: str,
    latin_filename: str,
    base_weight: float,
):
    """
    **Feature: tmdb-recognition-optimization, Property 21b: Latin Share Title No Boost**
    **Validates: Requirements 12.5**

    Latin share_title with Latin filename should NOT get weight boost.
    """
    assume(has_latin_text(latin_title))
    assume(has_latin_text(latin_filename))

    new_weight = weight_cjk_share_title(latin_title, latin_filename, base_weight)

    # Weight should stay the same
    assert new_weight == base_weight, f"Unexpected weight change for Latin/Latin: {base_weight} -> {new_weight}"


@given(
    cjk_title=cjk_titles,
    cjk_filename=cjk_titles,
    base_weight=st.floats(min_value=0.5, max_value=2.0, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=100)
def test_cjk_share_title_cjk_filename_no_boost(
    cjk_title: str,
    cjk_filename: str,
    base_weight: float,
):
    """
    **Feature: tmdb-recognition-optimization, Property 21c: CJK/CJK No Boost**
    **Validates: Requirements 12.5**

    CJK share_title with CJK filename should NOT get weight boost.
    """
    assume(has_cjk_text(cjk_title))
    assume(has_cjk_text(cjk_filename))

    new_weight = weight_cjk_share_title(cjk_title, cjk_filename, base_weight)

    # Weight should stay the same (both CJK)
    assert new_weight == base_weight, f"Unexpected weight change for CJK/CJK: {base_weight} -> {new_weight}"


# =============================================================================
# Additional helper function tests
# =============================================================================


@given(text=mixed_titles)
@settings(max_examples=100)
def test_similarity_bounds(text: str):
    """
    **Feature: tmdb-recognition-optimization, Property: Similarity Bounds**

    Similarity should always be between 0.0 and 1.0.
    """
    assume(text.strip())

    # Self similarity
    sim = _simple_similarity(text, text)
    assert 0.0 <= sim <= 1.0, f"Similarity out of bounds: {sim}"

    # With different text
    sim2 = _simple_similarity(text, "completely different xyz 123")
    assert 0.0 <= sim2 <= 1.0, f"Similarity out of bounds: {sim2}"
