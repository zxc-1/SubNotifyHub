# -*- coding: utf-8 -*-
"""Property tests for TMDB search cache.

**Feature: share-resolver-optimization, Property 9: Search Cache LRU Eviction**
**Feature: share-resolver-optimization, Property 10: Search Cache Key Uniqueness**

These tests verify that the search cache works correctly.
"""
from __future__ import annotations

import pytest
import time
from hypothesis import given, settings, assume
import hypothesis.strategies as st
from typing import List, Optional, Dict, Any

from application.usecases.share_resolver.search_cache import (
    LRUSearchCache,
    CacheStats,
    CacheEntry,
    get_search_cache,
    reset_search_cache,
)


# =============================================================================
# Strategies
# =============================================================================

# Query strings
query_strategy = st.text(
    alphabet=st.sampled_from("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 大主宰三体"),
    min_size=1,
    max_size=50,
)

# Year values
year_strategy = st.one_of(
    st.none(),
    st.integers(min_value=1900, max_value=2030),
)

# Media types
media_type_strategy = st.sampled_from(["movie", "tv", "multi"])

# Search results
result_strategy = st.lists(
    st.fixed_dictionaries({
        "id": st.integers(min_value=1, max_value=999999),
        "title": st.text(min_size=1, max_size=50),
    }),
    min_size=0,
    max_size=10,
)


# =============================================================================
# Property 9: Search Cache LRU Eviction
# =============================================================================

class TestSearchCacheLRUEviction:
    """
    **Feature: share-resolver-optimization, Property 9: Search Cache LRU Eviction**
    
    Tests that LRU eviction works correctly.
    """

    def test_eviction_when_full(self):
        """Oldest entries are evicted when cache is full."""
        cache = LRUSearchCache(max_size=3, ttl_sec=3600.0)
        
        # Fill cache
        cache.set("query1", None, "movie", [{"id": 1}])
        cache.set("query2", None, "movie", [{"id": 2}])
        cache.set("query3", None, "movie", [{"id": 3}])
        
        assert cache.size() == 3
        
        # Add one more - should evict query1
        cache.set("query4", None, "movie", [{"id": 4}])
        
        assert cache.size() == 3
        assert cache.get("query1", None, "movie") is None  # Evicted
        assert cache.get("query2", None, "movie") is not None
        assert cache.get("query3", None, "movie") is not None
        assert cache.get("query4", None, "movie") is not None

    def test_lru_order_updated_on_get(self):
        """Getting an entry moves it to most recently used."""
        cache = LRUSearchCache(max_size=3, ttl_sec=3600.0)
        
        # Fill cache
        cache.set("query1", None, "movie", [{"id": 1}])
        cache.set("query2", None, "movie", [{"id": 2}])
        cache.set("query3", None, "movie", [{"id": 3}])
        
        # Access query1 - moves it to end
        cache.get("query1", None, "movie")
        
        # Add new entry - should evict query2 (now oldest)
        cache.set("query4", None, "movie", [{"id": 4}])
        
        assert cache.get("query1", None, "movie") is not None  # Still there
        assert cache.get("query2", None, "movie") is None  # Evicted
        assert cache.get("query3", None, "movie") is not None
        assert cache.get("query4", None, "movie") is not None

    def test_eviction_count_tracked(self):
        """Eviction count is tracked in stats."""
        cache = LRUSearchCache(max_size=2, ttl_sec=3600.0)
        
        cache.set("query1", None, "movie", [{"id": 1}])
        cache.set("query2", None, "movie", [{"id": 2}])
        cache.set("query3", None, "movie", [{"id": 3}])  # Evicts query1
        cache.set("query4", None, "movie", [{"id": 4}])  # Evicts query2
        
        stats = cache.get_stats()
        assert stats["evictions"] == 2

    @settings(max_examples=20)
    @given(
        queries=st.lists(query_strategy, min_size=5, max_size=20),
        max_size=st.integers(min_value=2, max_value=10),
    )
    def test_cache_never_exceeds_max_size(self, queries: List[str], max_size: int):
        """Cache size never exceeds max_size."""
        cache = LRUSearchCache(max_size=max_size, ttl_sec=3600.0)
        
        for i, q in enumerate(queries):
            cache.set(q, None, "movie", [{"id": i}])
            assert cache.size() <= max_size


# =============================================================================
# Property 10: Search Cache Key Uniqueness
# =============================================================================

class TestSearchCacheKeyUniqueness:
    """
    **Feature: share-resolver-optimization, Property 10: Search Cache Key Uniqueness**
    
    Tests that cache keys are unique and consistent.
    """

    @settings(max_examples=20)
    @given(
        query=query_strategy,
        year=year_strategy,
        media_type=media_type_strategy,
    )
    def test_same_params_same_key(self, query: str, year: Optional[int], media_type: str):
        """Same parameters produce same cache key."""
        cache = LRUSearchCache()
        
        key1 = cache._make_key(query, year, media_type)
        key2 = cache._make_key(query, year, media_type)
        
        assert key1 == key2

    @settings(max_examples=20)
    @given(
        query=query_strategy,
        year=year_strategy,
        media_type=media_type_strategy,
    )
    def test_key_case_insensitive(self, query: str, year: Optional[int], media_type: str):
        """Keys are case-insensitive for query and media_type."""
        cache = LRUSearchCache()
        
        key_lower = cache._make_key(query.lower(), year, media_type.lower())
        key_upper = cache._make_key(query.upper(), year, media_type.upper())
        
        assert key_lower == key_upper

    def test_different_years_different_keys(self):
        """Different years produce different keys."""
        cache = LRUSearchCache()
        
        key_none = cache._make_key("query", None, "movie")
        key_2020 = cache._make_key("query", 2020, "movie")
        key_2021 = cache._make_key("query", 2021, "movie")
        
        assert key_none != key_2020
        assert key_2020 != key_2021
        assert key_none != key_2021

    def test_different_media_types_different_keys(self):
        """Different media types produce different keys."""
        cache = LRUSearchCache()
        
        key_movie = cache._make_key("query", 2020, "movie")
        key_tv = cache._make_key("query", 2020, "tv")
        key_multi = cache._make_key("query", 2020, "multi")
        
        assert key_movie != key_tv
        assert key_tv != key_multi
        assert key_movie != key_multi

    @settings(max_examples=20)
    @given(
        query=query_strategy,
        year=year_strategy,
        media_type=media_type_strategy,
        results=result_strategy,
    )
    def test_set_get_roundtrip(self, query: str, year: Optional[int], media_type: str, results: List[Dict]):
        """Set and get return same results."""
        cache = LRUSearchCache(max_size=100, ttl_sec=3600.0)
        
        cache.set(query, year, media_type, results)
        retrieved = cache.get(query, year, media_type)
        
        assert retrieved == results


# =============================================================================
# TTL Expiration Tests
# =============================================================================

class TestSearchCacheTTL:
    """Tests for TTL expiration."""

    def test_entry_expires_after_ttl(self):
        """Entries expire after TTL."""
        cache = LRUSearchCache(max_size=10, ttl_sec=0.1)  # 100ms TTL
        
        cache.set("query", None, "movie", [{"id": 1}])
        
        # Should be there immediately
        assert cache.get("query", None, "movie") is not None
        
        # Wait for expiration
        time.sleep(0.15)
        
        # Should be expired
        assert cache.get("query", None, "movie") is None

    def test_expiration_tracked_in_stats(self):
        """Expirations are tracked in stats."""
        cache = LRUSearchCache(max_size=10, ttl_sec=0.1)
        
        cache.set("query", None, "movie", [{"id": 1}])
        time.sleep(0.15)
        cache.get("query", None, "movie")  # Triggers expiration check
        
        stats = cache.get_stats()
        assert stats["expirations"] == 1

    def test_contains_respects_ttl(self):
        """contains() returns False for expired entries."""
        cache = LRUSearchCache(max_size=10, ttl_sec=0.1)
        
        cache.set("query", None, "movie", [{"id": 1}])
        assert cache.contains("query", None, "movie") is True
        
        time.sleep(0.15)
        assert cache.contains("query", None, "movie") is False


# =============================================================================
# Statistics Tests
# =============================================================================

class TestSearchCacheStats:
    """Tests for cache statistics."""

    def test_hit_miss_tracking(self):
        """Hits and misses are tracked correctly."""
        cache = LRUSearchCache(max_size=10, ttl_sec=3600.0)
        
        # Miss
        cache.get("query1", None, "movie")
        
        # Set and hit
        cache.set("query2", None, "movie", [{"id": 2}])
        cache.get("query2", None, "movie")
        
        stats = cache.get_stats()
        assert stats["hits"] == 1
        assert stats["misses"] == 1

    def test_hit_rate_calculation(self):
        """Hit rate is calculated correctly."""
        stats = CacheStats(hits=3, misses=1)
        assert stats.hit_rate() == 0.75
        
        stats = CacheStats(hits=0, misses=0)
        assert stats.hit_rate() == 0.0

    def test_stats_reset(self):
        """Stats can be reset."""
        cache = LRUSearchCache(max_size=10, ttl_sec=3600.0)
        
        cache.get("query", None, "movie")  # Miss
        cache.set("query", None, "movie", [{"id": 1}])
        cache.get("query", None, "movie")  # Hit
        
        cache.reset_stats()
        
        stats = cache.get_stats()
        assert stats["hits"] == 0
        assert stats["misses"] == 0


# =============================================================================
# Thread Safety Tests
# =============================================================================

class TestSearchCacheThreadSafety:
    """Tests for thread safety."""

    def test_concurrent_access(self):
        """Cache handles concurrent access."""
        import threading
        
        cache = LRUSearchCache(max_size=100, ttl_sec=3600.0)
        errors = []
        
        def writer(thread_id: int):
            try:
                for i in range(50):
                    cache.set(f"query_{thread_id}_{i}", None, "movie", [{"id": i}])
            except Exception as e:
                errors.append(e)
        
        def reader(thread_id: int):
            try:
                for i in range(50):
                    cache.get(f"query_{thread_id}_{i}", None, "movie")
            except Exception as e:
                errors.append(e)
        
        threads = []
        for i in range(5):
            threads.append(threading.Thread(target=writer, args=(i,)))
            threads.append(threading.Thread(target=reader, args=(i,)))
        
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        
        assert len(errors) == 0, f"Errors during concurrent access: {errors}"


# =============================================================================
# Global Cache Tests
# =============================================================================

class TestGlobalSearchCache:
    """Tests for global cache instance."""

    def test_get_search_cache_singleton(self):
        """get_search_cache returns same instance."""
        reset_search_cache()
        
        cache1 = get_search_cache()
        cache2 = get_search_cache()
        
        assert cache1 is cache2

    def test_reset_search_cache(self):
        """reset_search_cache creates new instance."""
        cache1 = get_search_cache()
        cache1.set("query", None, "movie", [{"id": 1}])
        
        reset_search_cache()
        
        cache2 = get_search_cache()
        assert cache2.get("query", None, "movie") is None
