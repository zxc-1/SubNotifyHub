"""Property tests for cache configuration.

**Feature: hardcoded-config-unification, Property 3: 缓存配置获取**
**Validates: Requirements 3.3, 3.4**

For any cache category, get_cache_ttl() and get_cache_size() should return
positive integers; if valid environment variables are set, they should use
those values.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Optional

import pytest

try:
    from hypothesis import given, strategies as st, settings, assume
    HAS_HYPOTHESIS = True
except ImportError:
    HAS_HYPOTHESIS = False
    def given(*args, **kwargs):
        def decorator(func):
            return pytest.mark.skip(reason="hypothesis not installed")(func)
        return decorator
    
    def settings(*args, **kwargs):
        def decorator(func):
            return func
        return decorator
    
    def assume(condition):
        pass
    
    class st:
        @staticmethod
        def integers(*args, **kwargs):
            return None
        @staticmethod
        def sampled_from(*args, **kwargs):
            return None


from settings.caches import (
    CacheTTL,
    CacheSize,
    CacheConfig,
    get_cache_ttl,
    get_cache_size,
    get_cache_config,
    _TTL_DEFAULTS,
    _SIZE_DEFAULTS,
    _FALLBACK_TTL,
    _FALLBACK_SIZE,
)


# === Test Fixtures ===

# All categories
ALL_TTL_CATEGORIES = list(CacheTTL)
ALL_SIZE_CATEGORIES = list(CacheSize)

# Invalid values for testing
INVALID_INT_VALUES = [
    "abc",           # non-numeric
    "-1",            # negative
    "0",             # zero
    "1.5",           # float (not int)
    "",              # empty
    "  ",            # whitespace only
    "null",          # string null
    "inf",           # infinity
]


# === Helper Context Manager ===

@contextmanager
def env_var(key: str, value: Optional[str]):
    """Context manager to temporarily set/unset an environment variable."""
    old_value = os.environ.get(key)
    try:
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
        yield
    finally:
        if old_value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = old_value


# === Unit Tests ===

class TestCacheTTLEnum:
    """Unit tests for CacheTTL enum."""

    def test_all_categories_have_defaults(self):
        """All TTL categories should have default values defined."""
        for category in CacheTTL:
            assert category in _TTL_DEFAULTS, \
                f"Category {category} should have a default value"

    def test_default_values_are_positive(self):
        """All default TTL values should be positive."""
        for category, value in _TTL_DEFAULTS.items():
            assert value > 0, \
                f"Default for {category} should be positive, got {value}"

    def test_category_values_are_strings(self):
        """All category values should be strings (for env var naming)."""
        for category in CacheTTL:
            assert isinstance(category.value, str), \
                f"Category {category} value should be string"


class TestCacheSizeEnum:
    """Unit tests for CacheSize enum."""

    def test_all_categories_have_defaults(self):
        """All size categories should have default values defined."""
        for category in CacheSize:
            assert category in _SIZE_DEFAULTS, \
                f"Category {category} should have a default value"

    def test_default_values_are_positive(self):
        """All default size values should be positive."""
        for category, value in _SIZE_DEFAULTS.items():
            assert value > 0, \
                f"Default for {category} should be positive, got {value}"

    def test_category_values_are_strings(self):
        """All category values should be strings (for env var naming)."""
        for category in CacheSize:
            assert isinstance(category.value, str), \
                f"Category {category} value should be string"


class TestCacheConfigDataclass:
    """Unit tests for CacheConfig dataclass."""

    def test_create_config(self):
        """CacheConfig should store ttl and size."""
        config = CacheConfig(ttl_seconds=300, max_size=500)
        
        assert config.ttl_seconds == 300
        assert config.max_size == 500

    def test_frozen_dataclass(self):
        """CacheConfig should be immutable."""
        config = CacheConfig(ttl_seconds=300, max_size=500)
        
        with pytest.raises(Exception):  # FrozenInstanceError
            config.ttl_seconds = 600


class TestGetCacheTTLBasic:
    """Basic unit tests for get_cache_ttl function."""

    def test_returns_default_when_no_env(self):
        """get_cache_ttl should return default when no env var is set."""
        env_key = f"CACHE_TTL_{CacheTTL.SHORT.value.upper()}"
        with env_var(env_key, None):
            result = get_cache_ttl(CacheTTL.SHORT)
            expected = _TTL_DEFAULTS[CacheTTL.SHORT]
            assert result == expected

    def test_returns_env_value_when_set(self):
        """get_cache_ttl should return env value when valid env var is set."""
        env_key = f"CACHE_TTL_{CacheTTL.SHORT.value.upper()}"
        with env_var(env_key, "120"):
            result = get_cache_ttl(CacheTTL.SHORT)
            assert result == 120

    @pytest.mark.parametrize("invalid_value", INVALID_INT_VALUES)
    def test_returns_default_on_invalid_env(self, invalid_value):
        """get_cache_ttl should return default on invalid env value."""
        env_key = f"CACHE_TTL_{CacheTTL.SHORT.value.upper()}"
        with env_var(env_key, invalid_value):
            result = get_cache_ttl(CacheTTL.SHORT)
            expected = _TTL_DEFAULTS[CacheTTL.SHORT]
            assert result == expected

    @pytest.mark.parametrize("category", ALL_TTL_CATEGORIES)
    def test_all_categories_return_positive(self, category):
        """All TTL categories should return positive values."""
        env_key = f"CACHE_TTL_{category.value.upper()}"
        with env_var(env_key, None):
            result = get_cache_ttl(category)
            assert result > 0, f"TTL for {category} should be positive"


class TestGetCacheSizeBasic:
    """Basic unit tests for get_cache_size function."""

    def test_returns_default_when_no_env(self):
        """get_cache_size should return default when no env var is set."""
        env_key = f"CACHE_SIZE_{CacheSize.MEDIUM.value.upper()}"
        with env_var(env_key, None):
            result = get_cache_size(CacheSize.MEDIUM)
            expected = _SIZE_DEFAULTS[CacheSize.MEDIUM]
            assert result == expected

    def test_returns_env_value_when_set(self):
        """get_cache_size should return env value when valid env var is set."""
        env_key = f"CACHE_SIZE_{CacheSize.MEDIUM.value.upper()}"
        with env_var(env_key, "2000"):
            result = get_cache_size(CacheSize.MEDIUM)
            assert result == 2000

    @pytest.mark.parametrize("invalid_value", INVALID_INT_VALUES)
    def test_returns_default_on_invalid_env(self, invalid_value):
        """get_cache_size should return default on invalid env value."""
        env_key = f"CACHE_SIZE_{CacheSize.MEDIUM.value.upper()}"
        with env_var(env_key, invalid_value):
            result = get_cache_size(CacheSize.MEDIUM)
            expected = _SIZE_DEFAULTS[CacheSize.MEDIUM]
            assert result == expected

    @pytest.mark.parametrize("category", ALL_SIZE_CATEGORIES)
    def test_all_categories_return_positive(self, category):
        """All size categories should return positive values."""
        env_key = f"CACHE_SIZE_{category.value.upper()}"
        with env_var(env_key, None):
            result = get_cache_size(category)
            assert result > 0, f"Size for {category} should be positive"


class TestGetCacheConfigBasic:
    """Basic unit tests for get_cache_config function."""

    def test_returns_combined_config(self):
        """get_cache_config should return combined TTL and size."""
        ttl_key = f"CACHE_TTL_{CacheTTL.MEDIUM.value.upper()}"
        size_key = f"CACHE_SIZE_{CacheSize.SMALL.value.upper()}"
        
        with env_var(ttl_key, None):
            with env_var(size_key, None):
                config = get_cache_config(CacheTTL.MEDIUM, CacheSize.SMALL)
                
                assert config.ttl_seconds == _TTL_DEFAULTS[CacheTTL.MEDIUM]
                assert config.max_size == _SIZE_DEFAULTS[CacheSize.SMALL]

    def test_uses_env_overrides(self):
        """get_cache_config should use env overrides for both values."""
        ttl_key = f"CACHE_TTL_{CacheTTL.MEDIUM.value.upper()}"
        size_key = f"CACHE_SIZE_{CacheSize.SMALL.value.upper()}"
        
        with env_var(ttl_key, "300"):
            with env_var(size_key, "100"):
                config = get_cache_config(CacheTTL.MEDIUM, CacheSize.SMALL)
                
                assert config.ttl_seconds == 300
                assert config.max_size == 100


# === Property-Based Tests ===

if HAS_HYPOTHESIS:
    # Strategies
    ttl_category_strategy = st.sampled_from(ALL_TTL_CATEGORIES)
    size_category_strategy = st.sampled_from(ALL_SIZE_CATEGORIES)
    positive_int_strategy = st.integers(min_value=1, max_value=1000000)

    class TestCacheConfigProperty:
        """Property-based tests for cache configuration.
        
        Feature: hardcoded-config-unification, Property 3: 缓存配置获取
        Validates: Requirements 3.3, 3.4
        """

        @settings(max_examples=100)
        @given(
            category=ttl_category_strategy,
            ttl_value=positive_int_strategy,
        )
        def test_env_ttl_override(
            self, category: CacheTTL, ttl_value: int
        ):
            """
            Property 3: 缓存配置获取
            
            For any TTL category, when a valid positive environment
            variable is set, get_cache_ttl() should return that value.
            
            Validates: Requirements 3.3
            """
            env_key = f"CACHE_TTL_{category.value.upper()}"
            with env_var(env_key, str(ttl_value)):
                result = get_cache_ttl(category)
                assert result == ttl_value, \
                    f"Expected TTL {ttl_value}, got {result}"

        @settings(max_examples=100)
        @given(
            category=size_category_strategy,
            size_value=positive_int_strategy,
        )
        def test_env_size_override(
            self, category: CacheSize, size_value: int
        ):
            """
            Property 3: 缓存配置获取
            
            For any size category, when a valid positive environment
            variable is set, get_cache_size() should return that value.
            
            Validates: Requirements 3.3
            """
            env_key = f"CACHE_SIZE_{category.value.upper()}"
            with env_var(env_key, str(size_value)):
                result = get_cache_size(category)
                assert result == size_value, \
                    f"Expected size {size_value}, got {result}"

        @settings(max_examples=100)
        @given(category=ttl_category_strategy)
        def test_no_env_returns_default_ttl(self, category: CacheTTL):
            """
            Property 3: 缓存配置获取
            
            For any TTL category, when no environment variable is set,
            get_cache_ttl() should return the predefined default value.
            
            Validates: Requirements 3.4
            """
            env_key = f"CACHE_TTL_{category.value.upper()}"
            with env_var(env_key, None):
                result = get_cache_ttl(category)
                expected = _TTL_DEFAULTS.get(category, _FALLBACK_TTL)
                assert result == expected, \
                    f"Expected default {expected}, got {result}"

        @settings(max_examples=100)
        @given(category=size_category_strategy)
        def test_no_env_returns_default_size(self, category: CacheSize):
            """
            Property 3: 缓存配置获取
            
            For any size category, when no environment variable is set,
            get_cache_size() should return the predefined default value.
            
            Validates: Requirements 3.4
            """
            env_key = f"CACHE_SIZE_{category.value.upper()}"
            with env_var(env_key, None):
                result = get_cache_size(category)
                expected = _SIZE_DEFAULTS.get(category, _FALLBACK_SIZE)
                assert result == expected, \
                    f"Expected default {expected}, got {result}"

        @settings(max_examples=100)
        @given(category=ttl_category_strategy)
        def test_ttl_always_positive(self, category: CacheTTL):
            """
            Property 3: 缓存配置获取
            
            For any TTL category, get_cache_ttl() should always return
            a positive integer.
            
            Validates: Requirements 3.3, 3.4
            """
            env_key = f"CACHE_TTL_{category.value.upper()}"
            with env_var(env_key, None):
                result = get_cache_ttl(category)
                assert result > 0, \
                    f"TTL for {category} should be positive, got {result}"
                assert isinstance(result, int), \
                    f"TTL should be int, got {type(result).__name__}"

        @settings(max_examples=100)
        @given(category=size_category_strategy)
        def test_size_always_positive(self, category: CacheSize):
            """
            Property 3: 缓存配置获取
            
            For any size category, get_cache_size() should always return
            a positive integer.
            
            Validates: Requirements 3.3, 3.4
            """
            env_key = f"CACHE_SIZE_{category.value.upper()}"
            with env_var(env_key, None):
                result = get_cache_size(category)
                assert result > 0, \
                    f"Size for {category} should be positive, got {result}"
                assert isinstance(result, int), \
                    f"Size should be int, got {type(result).__name__}"

        @settings(max_examples=100)
        @given(
            ttl_category=ttl_category_strategy,
            size_category=size_category_strategy,
            ttl_value=positive_int_strategy,
            size_value=positive_int_strategy,
        )
        def test_combined_config_uses_env(
            self, ttl_category: CacheTTL, size_category: CacheSize,
            ttl_value: int, size_value: int
        ):
            """
            Property 3: 缓存配置获取
            
            For any combination of TTL and size categories, when environment
            variables are set, get_cache_config() should use those values.
            
            Validates: Requirements 3.3, 3.4
            """
            ttl_key = f"CACHE_TTL_{ttl_category.value.upper()}"
            size_key = f"CACHE_SIZE_{size_category.value.upper()}"
            
            with env_var(ttl_key, str(ttl_value)):
                with env_var(size_key, str(size_value)):
                    config = get_cache_config(ttl_category, size_category)
                    
                    assert config.ttl_seconds == ttl_value, \
                        f"Expected TTL {ttl_value}, got {config.ttl_seconds}"
                    assert config.max_size == size_value, \
                        f"Expected size {size_value}, got {config.max_size}"
