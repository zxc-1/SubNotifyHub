"""Property tests for configuration validation.

**Feature: hardcoded-config-unification, Property 5: 配置验证**
**Validates: Requirements 6.1, 6.2, 6.3, 6.4**

For any invalid configuration value (negative, non-numeric, etc.), the system
should log a warning and return the default value without raising an exception.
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
        def floats(*args, **kwargs):
            return None
        @staticmethod
        def integers(*args, **kwargs):
            return None
        @staticmethod
        def sampled_from(*args, **kwargs):
            return None
        @staticmethod
        def text(*args, **kwargs):
            return None


from settings.timeouts import (
    TimeoutCategory,
    get_timeout,
    _TIMEOUT_DEFAULTS,
)
from settings.retries import (
    RetryCategory,
    get_retry_config,
    _RETRY_DEFAULTS,
)
from settings.caches import (
    CacheTTL,
    CacheSize,
    get_cache_ttl,
    get_cache_size,
    _TTL_DEFAULTS,
    _SIZE_DEFAULTS,
)
from settings.database import (
    DBConfig,
    get_db_config,
    _DB_DEFAULTS,
    _INT_KEYS,
)


# === Test Fixtures ===

# Invalid values that should trigger validation warnings
INVALID_NUMERIC_VALUES = [
    "abc",           # non-numeric
    "hello world",   # text
    "12.34.56",      # malformed
    "",              # empty
    "  ",            # whitespace only
    "null",          # string null
    "None",          # string None
    "NaN",           # not a number
    "undefined",     # undefined
    "[]",            # array
    "{}",            # object
]

NEGATIVE_VALUES = [
    "-1",
    "-0.5",
    "-100",
    "-999.99",
]

ZERO_VALUES = [
    "0",
    "0.0",
    "00",
]

INFINITY_VALUES = [
    "inf",
    "Inf",
    "INF",
    "infinity",
    "-inf",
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

class TestTimeoutValidation:
    """Tests for timeout configuration validation.
    
    Property 5: 配置验证
    Validates: Requirements 6.1
    """

    @pytest.mark.parametrize("invalid_value", INVALID_NUMERIC_VALUES)
    def test_invalid_timeout_returns_default(self, invalid_value):
        """Invalid timeout values should return default without exception."""
        category = TimeoutCategory.HTTP_DEFAULT
        env_key = f"TIMEOUT_{category.value.upper()}"
        
        with env_var(env_key, invalid_value):
            # Should not raise
            result = get_timeout(category)
            expected = _TIMEOUT_DEFAULTS[category]
            assert result == expected

    @pytest.mark.parametrize("negative_value", NEGATIVE_VALUES)
    def test_negative_timeout_returns_default(self, negative_value):
        """Negative timeout values should return default."""
        category = TimeoutCategory.HTTP_DEFAULT
        env_key = f"TIMEOUT_{category.value.upper()}"
        
        with env_var(env_key, negative_value):
            result = get_timeout(category)
            expected = _TIMEOUT_DEFAULTS[category]
            assert result == expected

    @pytest.mark.parametrize("zero_value", ZERO_VALUES)
    def test_zero_timeout_returns_default(self, zero_value):
        """Zero timeout values should return default (must be positive)."""
        category = TimeoutCategory.HTTP_DEFAULT
        env_key = f"TIMEOUT_{category.value.upper()}"
        
        with env_var(env_key, zero_value):
            result = get_timeout(category)
            expected = _TIMEOUT_DEFAULTS[category]
            assert result == expected

    @pytest.mark.parametrize("inf_value", INFINITY_VALUES)
    def test_infinity_timeout_returns_default(self, inf_value):
        """Infinity timeout values should return default."""
        category = TimeoutCategory.HTTP_DEFAULT
        env_key = f"TIMEOUT_{category.value.upper()}"
        
        with env_var(env_key, inf_value):
            result = get_timeout(category)
            expected = _TIMEOUT_DEFAULTS[category]
            assert result == expected


class TestRetryValidation:
    """Tests for retry configuration validation.
    
    Property 5: 配置验证
    Validates: Requirements 6.2
    """

    @pytest.mark.parametrize("invalid_value", INVALID_NUMERIC_VALUES)
    def test_invalid_max_retries_returns_default(self, invalid_value):
        """Invalid max_retries values should return default without exception."""
        category = RetryCategory.HTTP_DEFAULT
        env_key = f"RETRY_{category.value.upper()}_MAX"
        
        with env_var(env_key, invalid_value):
            result = get_retry_config(category)
            expected = _RETRY_DEFAULTS[category]
            assert result.max_retries == expected.max_retries

    @pytest.mark.parametrize("negative_value", NEGATIVE_VALUES)
    def test_negative_max_retries_returns_default(self, negative_value):
        """Negative max_retries values should return default."""
        category = RetryCategory.HTTP_DEFAULT
        env_key = f"RETRY_{category.value.upper()}_MAX"
        
        with env_var(env_key, negative_value):
            result = get_retry_config(category)
            expected = _RETRY_DEFAULTS[category]
            assert result.max_retries == expected.max_retries

    @pytest.mark.parametrize("invalid_value", INVALID_NUMERIC_VALUES)
    def test_invalid_backoff_returns_default(self, invalid_value):
        """Invalid backoff values should return default without exception."""
        category = RetryCategory.HTTP_DEFAULT
        env_key = f"RETRY_{category.value.upper()}_BACKOFF_BASE"
        
        with env_var(env_key, invalid_value):
            result = get_retry_config(category)
            expected = _RETRY_DEFAULTS[category]
            assert result.backoff_base == expected.backoff_base


class TestCacheValidation:
    """Tests for cache configuration validation.
    
    Property 5: 配置验证
    Validates: Requirements 6.3
    """

    @pytest.mark.parametrize("invalid_value", INVALID_NUMERIC_VALUES)
    def test_invalid_ttl_returns_default(self, invalid_value):
        """Invalid TTL values should return default without exception."""
        category = CacheTTL.SHORT
        env_key = f"CACHE_TTL_{category.value.upper()}"
        
        with env_var(env_key, invalid_value):
            result = get_cache_ttl(category)
            expected = _TTL_DEFAULTS[category]
            assert result == expected

    @pytest.mark.parametrize("invalid_value", INVALID_NUMERIC_VALUES)
    def test_invalid_size_returns_default(self, invalid_value):
        """Invalid size values should return default without exception."""
        category = CacheSize.MEDIUM
        env_key = f"CACHE_SIZE_{category.value.upper()}"
        
        with env_var(env_key, invalid_value):
            result = get_cache_size(category)
            expected = _SIZE_DEFAULTS[category]
            assert result == expected

    @pytest.mark.parametrize("negative_value", NEGATIVE_VALUES + ZERO_VALUES)
    def test_non_positive_ttl_returns_default(self, negative_value):
        """Non-positive TTL values should return default."""
        category = CacheTTL.SHORT
        env_key = f"CACHE_TTL_{category.value.upper()}"
        
        with env_var(env_key, negative_value):
            result = get_cache_ttl(category)
            expected = _TTL_DEFAULTS[category]
            assert result == expected

    @pytest.mark.parametrize("negative_value", NEGATIVE_VALUES + ZERO_VALUES)
    def test_non_positive_size_returns_default(self, negative_value):
        """Non-positive size values should return default."""
        category = CacheSize.MEDIUM
        env_key = f"CACHE_SIZE_{category.value.upper()}"
        
        with env_var(env_key, negative_value):
            result = get_cache_size(category)
            expected = _SIZE_DEFAULTS[category]
            assert result == expected


class TestDatabaseValidation:
    """Tests for database configuration validation.
    
    Property 5: 配置验证
    Validates: Requirements 6.4
    """

    @pytest.mark.parametrize("invalid_value", INVALID_NUMERIC_VALUES)
    def test_invalid_int_config_returns_default(self, invalid_value):
        """Invalid integer config values should return default without exception."""
        key = DBConfig.CONNECT_TIMEOUT
        env_key = f"DB_{key.value.upper()}"
        
        with env_var(env_key, invalid_value):
            result = get_db_config(key)
            expected = _DB_DEFAULTS[key]
            assert result == expected

    @pytest.mark.parametrize("negative_value", NEGATIVE_VALUES)
    def test_negative_int_config_returns_default(self, negative_value):
        """Negative integer config values should return default."""
        key = DBConfig.CONNECT_TIMEOUT
        env_key = f"DB_{key.value.upper()}"
        
        with env_var(env_key, negative_value):
            result = get_db_config(key)
            expected = _DB_DEFAULTS[key]
            assert result == expected


# === Property-Based Tests ===

if HAS_HYPOTHESIS:
    # Strategies for invalid values
    invalid_text_strategy = st.text(min_size=1, max_size=20).filter(
        lambda x: not x.strip().replace('.', '').replace('-', '').isdigit()
    )
    negative_float_strategy = st.floats(
        min_value=-1000.0, max_value=-0.001,
        allow_nan=False, allow_infinity=False
    )
    negative_int_strategy = st.integers(min_value=-1000, max_value=-1)

    class TestConfigValidationProperty:
        """Property-based tests for configuration validation.
        
        Feature: hardcoded-config-unification, Property 5: 配置验证
        Validates: Requirements 6.1, 6.2, 6.3, 6.4
        """

        @settings(max_examples=100)
        @given(
            category=st.sampled_from(list(TimeoutCategory)),
            negative_value=negative_float_strategy,
        )
        def test_negative_timeout_always_returns_default(
            self, category: TimeoutCategory, negative_value: float
        ):
            """
            Property 5: 配置验证
            
            For any timeout category and any negative value, get_timeout()
            should return the default value without raising an exception.
            
            Validates: Requirements 6.1
            """
            env_key = f"TIMEOUT_{category.value.upper()}"
            with env_var(env_key, str(negative_value)):
                result = get_timeout(category)
                expected = _TIMEOUT_DEFAULTS[category]
                assert result == expected, \
                    f"Negative value {negative_value} should return default {expected}, got {result}"

        @settings(max_examples=100)
        @given(
            category=st.sampled_from(list(RetryCategory)),
            negative_value=negative_int_strategy,
        )
        def test_negative_retry_always_returns_default(
            self, category: RetryCategory, negative_value: int
        ):
            """
            Property 5: 配置验证
            
            For any retry category and any negative value, get_retry_config()
            should return the default max_retries without raising an exception.
            
            Validates: Requirements 6.2
            """
            env_key = f"RETRY_{category.value.upper()}_MAX"
            with env_var(env_key, str(negative_value)):
                result = get_retry_config(category)
                expected = _RETRY_DEFAULTS[category]
                assert result.max_retries == expected.max_retries, \
                    f"Negative value {negative_value} should return default"

        @settings(max_examples=100)
        @given(
            category=st.sampled_from(list(CacheTTL)),
            negative_value=negative_int_strategy,
        )
        def test_negative_ttl_always_returns_default(
            self, category: CacheTTL, negative_value: int
        ):
            """
            Property 5: 配置验证
            
            For any TTL category and any negative value, get_cache_ttl()
            should return the default value without raising an exception.
            
            Validates: Requirements 6.3
            """
            env_key = f"CACHE_TTL_{category.value.upper()}"
            with env_var(env_key, str(negative_value)):
                result = get_cache_ttl(category)
                expected = _TTL_DEFAULTS[category]
                assert result == expected, \
                    f"Negative value {negative_value} should return default {expected}, got {result}"

        @settings(max_examples=100)
        @given(
            category=st.sampled_from(list(CacheSize)),
            negative_value=negative_int_strategy,
        )
        def test_negative_size_always_returns_default(
            self, category: CacheSize, negative_value: int
        ):
            """
            Property 5: 配置验证
            
            For any size category and any negative value, get_cache_size()
            should return the default value without raising an exception.
            
            Validates: Requirements 6.3
            """
            env_key = f"CACHE_SIZE_{category.value.upper()}"
            with env_var(env_key, str(negative_value)):
                result = get_cache_size(category)
                expected = _SIZE_DEFAULTS[category]
                assert result == expected, \
                    f"Negative value {negative_value} should return default {expected}, got {result}"

        @settings(max_examples=100)
        @given(
            key=st.sampled_from(list(_INT_KEYS)),
            negative_value=negative_int_strategy,
        )
        def test_negative_db_int_always_returns_default(
            self, key: DBConfig, negative_value: int
        ):
            """
            Property 5: 配置验证
            
            For any integer DB config key and any negative value,
            get_db_config() should return the default value without
            raising an exception.
            
            Validates: Requirements 6.4
            """
            env_key = f"DB_{key.value.upper()}"
            with env_var(env_key, str(negative_value)):
                result = get_db_config(key)
                expected = _DB_DEFAULTS[key]
                assert result == expected, \
                    f"Negative value {negative_value} should return default {expected}, got {result}"

        @settings(max_examples=100)
        @given(category=st.sampled_from(list(TimeoutCategory)))
        def test_timeout_never_raises_on_invalid(self, category: TimeoutCategory):
            """
            Property 5: 配置验证
            
            For any timeout category, get_timeout() should never raise
            an exception, regardless of environment variable value.
            
            Validates: Requirements 6.1
            """
            env_key = f"TIMEOUT_{category.value.upper()}"
            
            # Test with various invalid values
            for invalid in ["abc", "-1", "0", "inf", "", "null"]:
                with env_var(env_key, invalid):
                    # Should not raise
                    result = get_timeout(category)
                    assert result > 0, "Result should always be positive"

        @settings(max_examples=100)
        @given(category=st.sampled_from(list(RetryCategory)))
        def test_retry_never_raises_on_invalid(self, category: RetryCategory):
            """
            Property 5: 配置验证
            
            For any retry category, get_retry_config() should never raise
            an exception, regardless of environment variable value.
            
            Validates: Requirements 6.2
            """
            base_key = f"RETRY_{category.value.upper()}"
            
            # Test with various invalid values
            for invalid in ["abc", "-1", "inf", "", "null"]:
                with env_var(f"{base_key}_MAX", invalid):
                    # Should not raise
                    result = get_retry_config(category)
                    assert result.max_retries >= 0
