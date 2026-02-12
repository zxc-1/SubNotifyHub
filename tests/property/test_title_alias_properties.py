# -*- coding: utf-8 -*-
"""Property-based tests for title_alias.py module.

Tests the multi-language title alias matching functionality.

**Feature: share-resolver-optimization**

Properties tested:
- Property 2: Alias Matching Boosts Scores
- Property 3: Alias Cache TTL Enforcement
- Property 4: Alias Normalization Consistency

Validates: Requirements 2.2, 2.3, 2.6
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import pytest
from hypothesis import given, settings, strategies as st, assume

from application.usecases.share_resolver.title_alias import (
    normalize_alias,
    compute_alias_similarity,
    find_best_alias_match,
    _get_cached_aliases,
    _set_cached_aliases,
    _is_cache_expired,
    _ALIAS_CACHE_TTL_SEC,
    AliasCache,
    clear_alias_cache,
)


# =============================================================================
# Strategies
# =============================================================================

# Strategy for generating title strings (with at least some alphanumeric or CJK)
title_strategy = st.text(
    alphabet=st.sampled_from(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 "
        "大主宰轻年春风十里青春期末考试动漫电影电视剧"
    ),
    min_size=1,
    max_size=50,
).filter(lambda x: len(x.strip()) >= 1)

# Strategy for generating title strings with punctuation
title_with_punct_strategy = st.text(
    alphabet=st.sampled_from(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 "
        "大主宰轻年春风十里青春期末考试动漫电影电视剧"
        "!@#$%^&*()_+-=[]{}|;':\",./<>?"
    ),
    min_size=1,
    max_size=50,
)

# Strategy for generating CJK titles
cjk_title_strategy = st.text(
    alphabet=st.sampled_from("大主宰轻年春风十里青春期末考试动漫电影电视剧"),
    min_size=2,
    max_size=20,
)

# Strategy for generating Latin titles
latin_title_strategy = st.text(
    alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ "),
    min_size=3,
    max_size=30,
).filter(lambda x: len(x.strip()) >= 3)

# Strategy for generating alias lists
alias_list_strategy = st.lists(
    title_strategy,
    min_size=0,
    max_size=10,
)

# Strategy for TMDB IDs
tmdb_id_strategy = st.integers(min_value=1, max_value=999999)

# Strategy for media types
media_type_strategy = st.sampled_from(["movie", "tv"])


# =============================================================================
# Property 4: Alias Normalization Consistency (Idempotent)
# =============================================================================

@settings(max_examples=20)
@given(title=title_strategy)
def test_property_4_normalize_alias_idempotent(title: str):
    """
    **Feature: share-resolver-optimization, Property 4: Alias Normalization Consistency**
    
    *For any* title string, normalizing it twice SHALL produce the same result
    (idempotent), and the normalized form SHALL be lowercase without punctuation.
    
    **Validates: Requirements 2.6**
    """
    # First normalization
    norm1 = normalize_alias(title)
    
    # Second normalization (should be same as first)
    norm2 = normalize_alias(norm1)
    
    # Idempotent: normalize(normalize(x)) == normalize(x)
    assert norm1 == norm2, f"Normalization not idempotent: '{norm1}' != '{norm2}'"
    
    # Result should be lowercase
    assert norm1 == norm1.lower(), f"Normalized result not lowercase: '{norm1}'"
    
    # Result should not have leading/trailing whitespace
    assert norm1 == norm1.strip(), f"Normalized result has extra whitespace: '{norm1}'"


@settings(max_examples=20)
@given(title=title_strategy)
def test_property_4_normalize_alias_no_punctuation(title: str):
    """
    **Feature: share-resolver-optimization, Property 4: Alias Normalization Consistency**
    
    *For any* title string, the normalized form SHALL not contain punctuation
    (except CJK characters and alphanumeric).
    
    **Validates: Requirements 2.6**
    """
    import re
    
    norm = normalize_alias(title)
    
    # Check that only allowed characters remain
    # Allowed: a-z, 0-9, CJK, hiragana, katakana, spaces
    allowed_pattern = r"^[\w\s\u4e00-\u9fff\u3040-\u309f\u30a0-\u30ff]*$"
    
    assert re.match(allowed_pattern, norm), (
        f"Normalized result contains disallowed characters: '{norm}'"
    )


@settings(max_examples=20)
@given(title=st.just(""))
def test_property_4_normalize_alias_empty_string(title: str):
    """
    **Feature: share-resolver-optimization, Property 4: Alias Normalization Consistency**
    
    *For any* empty string, normalization SHALL return empty string.
    
    **Validates: Requirements 2.6**
    """
    norm = normalize_alias(title)
    assert norm == "", f"Empty string should normalize to empty: '{norm}'"


# =============================================================================
# Property 2: Alias Matching Boosts Scores
# =============================================================================

@settings(max_examples=20)
@given(
    query=cjk_title_strategy,
    alias=cjk_title_strategy,
)
def test_property_2_exact_match_similarity(query: str, alias: str):
    """
    **Feature: share-resolver-optimization, Property 2: Alias Matching Boosts Scores**
    
    *For any* query and alias that are identical after normalization,
    the similarity SHALL be 1.0.
    
    **Validates: Requirements 2.3**
    """
    assume(len(query.strip()) >= 2)
    
    # Same string should have similarity 1.0
    similarity = compute_alias_similarity(query, query)
    assert similarity == 1.0, f"Same string should have similarity 1.0: {similarity}"


@settings(max_examples=20)
@given(
    query=latin_title_strategy,
    aliases=st.lists(latin_title_strategy, min_size=1, max_size=5),
)
def test_property_2_find_best_alias_match_returns_best(query: str, aliases: List[str]):
    """
    **Feature: share-resolver-optimization, Property 2: Alias Matching Boosts Scores**
    
    *For any* query and list of aliases, find_best_alias_match SHALL return
    the alias with the highest similarity (if above threshold).
    
    **Validates: Requirements 2.3**
    """
    assume(len(query.strip()) >= 3)
    assume(all(len(a.strip()) >= 3 for a in aliases))
    
    best_alias, best_sim = find_best_alias_match(query, aliases, min_similarity=0.0)
    
    # Verify that returned similarity is the maximum
    for alias in aliases:
        sim = compute_alias_similarity(query, alias)
        assert sim <= best_sim + 0.001, (
            f"Found alias with higher similarity: {alias} ({sim}) > {best_alias} ({best_sim})"
        )


@settings(max_examples=20)
@given(
    query=latin_title_strategy,
    aliases=st.lists(latin_title_strategy, min_size=1, max_size=5),
    min_similarity=st.floats(min_value=0.01, max_value=1.0),  # Avoid 0.0 edge case
)
def test_property_2_find_best_alias_respects_threshold(
    query: str,
    aliases: List[str],
    min_similarity: float,
):
    """
    **Feature: share-resolver-optimization, Property 2: Alias Matching Boosts Scores**
    
    *For any* query, aliases, and threshold, find_best_alias_match SHALL only
    return a match if similarity >= threshold.
    
    **Validates: Requirements 2.3**
    """
    assume(len(query.strip()) >= 3)
    assume(all(len(a.strip()) >= 3 for a in aliases))
    
    best_alias, best_sim = find_best_alias_match(query, aliases, min_similarity=min_similarity)
    
    if best_alias is not None:
        # If we got a match, similarity must be >= threshold
        assert best_sim >= min_similarity, (
            f"Returned match below threshold: {best_sim} < {min_similarity}"
        )
    else:
        # If no match, all similarities must be below threshold
        for alias in aliases:
            sim = compute_alias_similarity(query, alias)
            assert sim < min_similarity, (
                f"Should have returned match: {alias} has sim {sim} >= {min_similarity}"
            )


# =============================================================================
# Property 3: Alias Cache TTL Enforcement
# =============================================================================

@settings(max_examples=20)
@given(
    tmdb_id=tmdb_id_strategy,
    media_type=media_type_strategy,
    aliases=alias_list_strategy,
)
def test_property_3_cache_stores_and_retrieves(
    tmdb_id: int,
    media_type: str,
    aliases: List[str],
):
    """
    **Feature: share-resolver-optimization, Property 3: Alias Cache TTL Enforcement**
    
    *For any* alias fetch, if a cached entry exists and is within TTL,
    the system SHALL return cached results without making an API call.
    
    **Validates: Requirements 2.2**
    """
    # Clear cache before test
    clear_alias_cache()
    
    # Store aliases
    _set_cached_aliases(tmdb_id, media_type, aliases)
    
    # Retrieve immediately (should be within TTL)
    cached = _get_cached_aliases(tmdb_id, media_type)
    
    assert cached is not None, "Cache should return entry immediately after set"
    assert cached.aliases == aliases, f"Cached aliases mismatch: {cached.aliases} != {aliases}"
    assert cached.tmdb_id == tmdb_id, f"Cached tmdb_id mismatch: {cached.tmdb_id} != {tmdb_id}"
    assert cached.media_type == media_type.lower(), (
        f"Cached media_type mismatch: {cached.media_type} != {media_type.lower()}"
    )
    
    # Clean up
    clear_alias_cache()


@settings(max_examples=20)
@given(
    tmdb_id=tmdb_id_strategy,
    media_type=media_type_strategy,
    aliases=alias_list_strategy,
)
def test_property_3_cache_key_uniqueness(
    tmdb_id: int,
    media_type: str,
    aliases: List[str],
):
    """
    **Feature: share-resolver-optimization, Property 3: Alias Cache TTL Enforcement**
    
    *For any* two different (tmdb_id, media_type) combinations,
    they SHALL be cached separately.
    
    **Validates: Requirements 2.2**
    """
    # Clear cache before test
    clear_alias_cache()
    
    # Store first entry
    _set_cached_aliases(tmdb_id, media_type, aliases)
    
    # Store second entry with different ID
    other_id = tmdb_id + 1
    other_aliases = ["other_alias"]
    _set_cached_aliases(other_id, media_type, other_aliases)
    
    # Retrieve both
    cached1 = _get_cached_aliases(tmdb_id, media_type)
    cached2 = _get_cached_aliases(other_id, media_type)
    
    assert cached1 is not None, "First entry should exist"
    assert cached2 is not None, "Second entry should exist"
    assert cached1.aliases == aliases, "First entry aliases mismatch"
    assert cached2.aliases == other_aliases, "Second entry aliases mismatch"
    
    # Clean up
    clear_alias_cache()


def test_property_3_cache_expiration():
    """
    **Feature: share-resolver-optimization, Property 3: Alias Cache TTL Enforcement**
    
    *For any* cached entry, if TTL has expired, the system SHALL NOT return
    the cached result.
    
    **Validates: Requirements 2.2**
    """
    # Create an expired cache entry
    expired_entry = AliasCache(
        aliases=["test_alias"],
        normalized_aliases=["test_alias"],
        timestamp=time.time() - _ALIAS_CACHE_TTL_SEC - 100,  # Expired
        tmdb_id=12345,
        media_type="movie",
    )
    
    # Check that it's expired
    assert _is_cache_expired(expired_entry), "Entry should be expired"
    
    # Create a fresh cache entry
    fresh_entry = AliasCache(
        aliases=["test_alias"],
        normalized_aliases=["test_alias"],
        timestamp=time.time(),  # Fresh
        tmdb_id=12345,
        media_type="movie",
    )
    
    # Check that it's not expired
    assert not _is_cache_expired(fresh_entry), "Entry should not be expired"


@settings(max_examples=20)
@given(
    tmdb_id=tmdb_id_strategy,
    media_type=media_type_strategy,
)
def test_property_3_cache_miss_returns_none(tmdb_id: int, media_type: str):
    """
    **Feature: share-resolver-optimization, Property 3: Alias Cache TTL Enforcement**
    
    *For any* (tmdb_id, media_type) not in cache, _get_cached_aliases SHALL
    return None.
    
    **Validates: Requirements 2.2**
    """
    # Clear cache before test
    clear_alias_cache()
    
    # Try to get non-existent entry
    cached = _get_cached_aliases(tmdb_id, media_type)
    
    assert cached is None, f"Cache should return None for non-existent entry: {cached}"
    
    # Clean up
    clear_alias_cache()


# =============================================================================
# Additional Property Tests
# =============================================================================

@settings(max_examples=20)
@given(
    query=title_strategy,
    alias=title_strategy,
)
def test_similarity_symmetric(query: str, alias: str):
    """
    **Feature: share-resolver-optimization, Property 2: Alias Matching Boosts Scores**
    
    *For any* two strings, similarity(a, b) SHALL equal similarity(b, a).
    
    **Validates: Requirements 2.3**
    """
    assume(len(query.strip()) >= 1)
    assume(len(alias.strip()) >= 1)
    
    sim_ab = compute_alias_similarity(query, alias)
    sim_ba = compute_alias_similarity(alias, query)
    
    assert abs(sim_ab - sim_ba) < 0.001, (
        f"Similarity not symmetric: {sim_ab} != {sim_ba}"
    )


@settings(max_examples=20)
@given(title=title_strategy)
def test_similarity_self_is_one(title: str):
    """
    **Feature: share-resolver-optimization, Property 2: Alias Matching Boosts Scores**
    
    *For any* non-empty string with alphanumeric/CJK content,
    similarity(x, x) SHALL be 1.0.
    
    **Validates: Requirements 2.3**
    """
    # Only test strings that have content after normalization
    norm = normalize_alias(title)
    assume(len(norm) >= 1)
    
    sim = compute_alias_similarity(title, title)
    
    assert sim == 1.0, f"Self-similarity should be 1.0: {sim}"


@settings(max_examples=20)
@given(
    query=title_strategy,
    alias=title_strategy,
)
def test_similarity_in_range(query: str, alias: str):
    """
    **Feature: share-resolver-optimization, Property 2: Alias Matching Boosts Scores**
    
    *For any* two strings, similarity SHALL be in range [0.0, 1.0].
    
    **Validates: Requirements 2.3**
    """
    sim = compute_alias_similarity(query, alias)
    
    assert 0.0 <= sim <= 1.0, f"Similarity out of range: {sim}"


@settings(max_examples=20)
@given(
    query=st.just(""),
    alias=title_strategy,
)
def test_similarity_empty_query_is_zero(query: str, alias: str):
    """
    **Feature: share-resolver-optimization, Property 2: Alias Matching Boosts Scores**
    
    *For any* empty query, similarity SHALL be 0.0.
    
    **Validates: Requirements 2.3**
    """
    sim = compute_alias_similarity(query, alias)
    
    assert sim == 0.0, f"Empty query should have similarity 0.0: {sim}"


@settings(max_examples=20)
@given(
    query=title_strategy,
    alias=st.just(""),
)
def test_similarity_empty_alias_is_zero(query: str, alias: str):
    """
    **Feature: share-resolver-optimization, Property 2: Alias Matching Boosts Scores**
    
    *For any* empty alias, similarity SHALL be 0.0.
    
    **Validates: Requirements 2.3**
    """
    sim = compute_alias_similarity(query, alias)
    
    assert sim == 0.0, f"Empty alias should have similarity 0.0: {sim}"
