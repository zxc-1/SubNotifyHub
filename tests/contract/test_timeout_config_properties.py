"""Property tests for timeout configuration.

**Feature: hardcoded-config-unification, Property 1: 超时配置获取**
**Validates: Requirements 1.3, 1.4**

For any timeout category, get_timeout() should return a positive value;
if a valid environment variable is set, it should return the env value;
otherwise it should return the default value.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any, Optional

import pytest

try:
    from hypothesis import given, strategies as st, settings, assume, HealthCheck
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
    
    class HealthCheck:
        function_scoped_fixture = None
    
    class st:
        @staticmethod
        def floats(*args, **kwargs):
            return None
        @staticmethod
        def sampled_from(*args, **kwargs):
            return None
        @staticmethod
        def one_of(*args):
            return None
        @staticmethod
        def integers(*args, **kwargs):
            return None
        @staticmethod
        def text(*args, **kwargs):
            return None
        @staticmethod
        def none():
            return None
        @staticmethod
        def just(x):
            return None


from settings.timeouts import (
    TimeoutCategory,
    get_timeout,
    get_db_busy_timeout_ms,
    _TIMEOUT_DEFAULTS,
    _FALLBACK_TIMEOUT,
)


# === Test Fixtures ===

# All timeout categories
ALL_TIMEOUT_CATEGORIES = list(TimeoutCategory)

# Valid positive timeout values for testing
VALID_TIMEOUT_VALUES = [0.1, 1.0, 5.0, 10.0, 30.0, 60.0, 120.0]

# Invalid timeout values (non-positive or non-numeric)
INVALID_TIMEOUT_VALUES = [
    "abc",           # non-numeric
    "-1.0",          # negative
    "0",             # zero
    "-0.5",          # negative float
    "",              # empty
    "  ",            # whitespace only
    "null",          # string null
    "None",          # string None
    "inf",           # infinity (not valid for timeout)
    "nan",           # not a number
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

class TestTimeoutCategoryEnum:
    """Unit tests for TimeoutCategory enum."""

    def test_all_categories_have_defaults(self):
        """All timeout categories should have default values defined."""
        for category in TimeoutCategory:
            assert category in _TIMEOUT_DEFAULTS, \
                f"Category {category} should have a default value"

    def test_default_values_are_positive(self):
        """All default timeout values should be positive."""
        for category, value in _TIMEOUT_DEFAULTS.items():
            assert value > 0, \
                f"Default for {category} should be positive, got {value}"

    def test_category_values_are_strings(self):
        """All category values should be strings (for env var naming)."""
        for category in TimeoutCategory:
            assert isinstance(category.value, str), \
                f"Category {category} value should be string"


class TestGetTimeoutBasic:
    """Basic unit tests for get_timeout function."""

    def test_returns_default_when_no_env(self):
        """get_timeout should return default when no env var is set."""
        env_key = f"TIMEOUT_{TimeoutCategory.HTTP_DEFAULT.value.upper()}"
        with env_var(env_key, None):
            result = get_timeout(TimeoutCategory.HTTP_DEFAULT)
            expected = _TIMEOUT_DEFAULTS[TimeoutCategory.HTTP_DEFAULT]
            assert result == expected

    def test_returns_env_value_when_set(self):
        """get_timeout should return env value when valid env var is set."""
        env_key = f"TIMEOUT_{TimeoutCategory.HTTP_DEFAULT.value.upper()}"
        with env_var(env_key, "25.0"):
            result = get_timeout(TimeoutCategory.HTTP_DEFAULT)
            assert result == 25.0

    def test_returns_custom_default_when_provided(self):
        """get_timeout should return custom default when provided."""
        env_key = f"TIMEOUT_{TimeoutCategory.HTTP_DEFAULT.value.upper()}"
        with env_var(env_key, None):
            result = get_timeout(TimeoutCategory.HTTP_DEFAULT, default=99.0)
            assert result == 99.0

    def test_env_overrides_custom_default(self):
        """Env value should override custom default."""
        env_key = f"TIMEOUT_{TimeoutCategory.HTTP_DEFAULT.value.upper()}"
        with env_var(env_key, "15.0"):
            result = get_timeout(TimeoutCategory.HTTP_DEFAULT, default=99.0)
            assert result == 15.0

    @pytest.mark.parametrize("invalid_value", INVALID_TIMEOUT_VALUES)
    def test_returns_default_on_invalid_env(self, invalid_value):
        """get_timeout should return default on invalid env value."""
        env_key = f"TIMEOUT_{TimeoutCategory.HTTP_DEFAULT.value.upper()}"
        with env_var(env_key, invalid_value):
            result = get_timeout(TimeoutCategory.HTTP_DEFAULT)
            expected = _TIMEOUT_DEFAULTS[TimeoutCategory.HTTP_DEFAULT]
            assert result == expected

    @pytest.mark.parametrize("category", ALL_TIMEOUT_CATEGORIES)
    def test_all_categories_return_positive(self, category):
        """All categories should return positive timeout values."""
        env_key = f"TIMEOUT_{category.value.upper()}"
        with env_var(env_key, None):
            result = get_timeout(category)
            assert result > 0, f"Timeout for {category} should be positive"


class TestGetDbBusyTimeoutMs:
    """Unit tests for get_db_busy_timeout_ms function."""

    def test_returns_milliseconds(self):
        """get_db_busy_timeout_ms should return value in milliseconds."""
        env_key = f"TIMEOUT_{TimeoutCategory.DB_BUSY.value.upper()}"
        with env_var(env_key, None):
            result = get_db_busy_timeout_ms()
            expected_seconds = _TIMEOUT_DEFAULTS[TimeoutCategory.DB_BUSY]
            expected_ms = int(expected_seconds * 1000)
            assert result == expected_ms

    def test_converts_env_value_to_ms(self):
        """get_db_busy_timeout_ms should convert env value to milliseconds."""
        env_key = f"TIMEOUT_{TimeoutCategory.DB_BUSY.value.upper()}"
        with env_var(env_key, "10.0"):  # 10 seconds
            result = get_db_busy_timeout_ms()
            assert result == 10000  # 10000 ms

    def test_returns_integer(self):
        """get_db_busy_timeout_ms should return an integer."""
        env_key = f"TIMEOUT_{TimeoutCategory.DB_BUSY.value.upper()}"
        with env_var(env_key, "7.5"):  # 7.5 seconds
            result = get_db_busy_timeout_ms()
            assert isinstance(result, int)
            assert result == 7500


# === Property-Based Tests ===

if HAS_HYPOTHESIS:
    # Strategies
    category_strategy = st.sampled_from(ALL_TIMEOUT_CATEGORIES)
    positive_float_strategy = st.floats(
        min_value=0.1, max_value=1000.0, 
        allow_nan=False, allow_infinity=False
    )
    custom_default_strategy = st.floats(
        min_value=0.1, max_value=500.0,
        allow_nan=False, allow_infinity=False
    )
    invalid_value_strategy = st.sampled_from(INVALID_TIMEOUT_VALUES)

    class TestTimeoutConfigProperty:
        """Property-based tests for timeout configuration.
        
        Feature: hardcoded-config-unification, Property 1: 超时配置获取
        Validates: Requirements 1.3, 1.4
        """

        @settings(max_examples=100)
        @given(
            category=category_strategy,
            env_value=positive_float_strategy,
        )
        def test_env_override_returns_env_value(
            self, category: TimeoutCategory, env_value: float
        ):
            """
            Property 1: 超时配置获取
            
            For any timeout category, when a valid positive environment
            variable is set, get_timeout() should return that value.
            
            Validates: Requirements 1.3
            """
            env_key = f"TIMEOUT_{category.value.upper()}"
            with env_var(env_key, str(env_value)):
                result = get_timeout(category)
                assert result == pytest.approx(env_value, rel=1e-6), \
                    f"Expected env value {env_value}, got {result}"

        @settings(max_examples=100)
        @given(category=category_strategy)
        def test_no_env_returns_default(self, category: TimeoutCategory):
            """
            Property 1: 超时配置获取
            
            For any timeout category, when no environment variable is set,
            get_timeout() should return the predefined default value.
            
            Validates: Requirements 1.4
            """
            env_key = f"TIMEOUT_{category.value.upper()}"
            with env_var(env_key, None):
                result = get_timeout(category)
                expected = _TIMEOUT_DEFAULTS.get(category, _FALLBACK_TIMEOUT)
                assert result == expected, \
                    f"Expected default {expected}, got {result}"

        @settings(max_examples=100)
        @given(
            category=category_strategy,
            custom_default=custom_default_strategy,
        )
        def test_custom_default_used_when_no_env(
            self, category: TimeoutCategory, custom_default: float
        ):
            """
            Property 1: 超时配置获取
            
            For any timeout category with custom default, when no environment
            variable is set, get_timeout() should return the custom default.
            
            Validates: Requirements 1.4
            """
            env_key = f"TIMEOUT_{category.value.upper()}"
            with env_var(env_key, None):
                result = get_timeout(category, default=custom_default)
                assert result == pytest.approx(custom_default, rel=1e-6), \
                    f"Expected custom default {custom_default}, got {result}"

        @settings(max_examples=100)
        @given(
            category=category_strategy,
            invalid_value=invalid_value_strategy,
        )
        def test_invalid_env_returns_default(
            self, category: TimeoutCategory, invalid_value: str
        ):
            """
            Property 1: 超时配置获取
            
            For any timeout category, when an invalid environment variable
            is set (non-positive or non-numeric), get_timeout() should
            return the default value without raising an exception.
            
            Validates: Requirements 1.3, 1.4
            """
            env_key = f"TIMEOUT_{category.value.upper()}"
            with env_var(env_key, invalid_value):
                # Should not raise
                result = get_timeout(category)
                expected = _TIMEOUT_DEFAULTS.get(category, _FALLBACK_TIMEOUT)
                assert result == expected, \
                    f"Expected default {expected} for invalid value '{invalid_value}', got {result}"

        @settings(max_examples=100)
        @given(category=category_strategy)
        def test_result_always_positive(self, category: TimeoutCategory):
            """
            Property 1: 超时配置获取
            
            For any timeout category, get_timeout() should always return
            a positive value, regardless of environment configuration.
            
            Validates: Requirements 1.3, 1.4
            """
            # Test with no env
            env_key = f"TIMEOUT_{category.value.upper()}"
            with env_var(env_key, None):
                result = get_timeout(category)
                assert result > 0, \
                    f"Timeout for {category} should be positive, got {result}"

        @settings(max_examples=100)
        @given(
            category=category_strategy,
            env_value=positive_float_strategy,
            custom_default=custom_default_strategy,
        )
        def test_env_overrides_custom_default(
            self, category: TimeoutCategory, env_value: float, 
            custom_default: float
        ):
            """
            Property 1: 超时配置获取
            
            For any timeout category, when both environment variable and
            custom default are provided, the environment variable should
            take precedence.
            
            Validates: Requirements 1.3
            """
            env_key = f"TIMEOUT_{category.value.upper()}"
            with env_var(env_key, str(env_value)):
                result = get_timeout(category, default=custom_default)
                assert result == pytest.approx(env_value, rel=1e-6), \
                    f"Env value {env_value} should override custom default {custom_default}, got {result}"


    class TestDbBusyTimeoutMsProperty:
        """Property-based tests for get_db_busy_timeout_ms.
        
        Feature: hardcoded-config-unification, Property 1: 超时配置获取
        Validates: Requirements 1.3, 1.4
        """

        @settings(max_examples=100)
        @given(seconds=positive_float_strategy)
        def test_converts_seconds_to_milliseconds(self, seconds: float):
            """
            Property 1: 超时配置获取
            
            For any valid timeout in seconds, get_db_busy_timeout_ms()
            should correctly convert to milliseconds.
            
            Validates: Requirements 1.3
            """
            env_key = f"TIMEOUT_{TimeoutCategory.DB_BUSY.value.upper()}"
            with env_var(env_key, str(seconds)):
                result = get_db_busy_timeout_ms()
                expected = int(seconds * 1000)
                assert result == expected, \
                    f"Expected {expected} ms for {seconds} seconds, got {result}"

        @settings(max_examples=100)
        @given(seconds=positive_float_strategy)
        def test_returns_integer(self, seconds: float):
            """
            Property 1: 超时配置获取
            
            For any input, get_db_busy_timeout_ms() should always return
            an integer value.
            
            Validates: Requirements 1.4
            """
            env_key = f"TIMEOUT_{TimeoutCategory.DB_BUSY.value.upper()}"
            with env_var(env_key, str(seconds)):
                result = get_db_busy_timeout_ms()
                assert isinstance(result, int), \
                    f"Result should be int, got {type(result).__name__}"
