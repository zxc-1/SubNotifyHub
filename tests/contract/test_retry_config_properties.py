"""Property tests for retry configuration.

**Feature: hardcoded-config-unification, Property 2: 重试配置获取**
**Validates: Requirements 2.3, 2.4, 2.5**

For any retry category, get_retry_config() should return a config containing
max_retries, backoff_base, backoff_max; if valid environment variables are set,
it should use those values.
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
        def sampled_from(*args, **kwargs):
            return None
        @staticmethod
        def integers(*args, **kwargs):
            return None


from settings.retries import (
    RetryCategory,
    RetryConfig,
    get_retry_config,
    _RETRY_DEFAULTS,
    _FALLBACK_RETRY,
)


# === Test Fixtures ===

# All retry categories
ALL_RETRY_CATEGORIES = list(RetryCategory)

# Invalid values for testing
INVALID_INT_VALUES = [
    "abc",           # non-numeric
    "-1",            # negative
    "1.5",           # float (not int)
    "",              # empty
    "  ",            # whitespace only
    "null",          # string null
    "inf",           # infinity
]

INVALID_FLOAT_VALUES = [
    "abc",           # non-numeric
    "-1.0",          # negative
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


@contextmanager
def env_vars(**kwargs):
    """Context manager to temporarily set multiple environment variables."""
    old_values = {k: os.environ.get(k) for k in kwargs}
    try:
        for k, v in kwargs.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        yield
    finally:
        for k, old_v in old_values.items():
            if old_v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = old_v


# === Unit Tests ===

class TestRetryCategoryEnum:
    """Unit tests for RetryCategory enum."""

    def test_all_categories_have_defaults(self):
        """All retry categories should have default values defined."""
        for category in RetryCategory:
            assert category in _RETRY_DEFAULTS, \
                f"Category {category} should have a default value"

    def test_default_values_are_valid(self):
        """All default retry configs should have valid values."""
        for category, config in _RETRY_DEFAULTS.items():
            assert config.max_retries >= 0, \
                f"max_retries for {category} should be non-negative"
            assert config.backoff_base >= 0, \
                f"backoff_base for {category} should be non-negative"
            assert config.backoff_max >= 0, \
                f"backoff_max for {category} should be non-negative"

    def test_category_values_are_strings(self):
        """All category values should be strings (for env var naming)."""
        for category in RetryCategory:
            assert isinstance(category.value, str), \
                f"Category {category} value should be string"


class TestRetryConfigDataclass:
    """Unit tests for RetryConfig dataclass."""

    def test_create_method(self):
        """RetryConfig.create should create valid config."""
        config = RetryConfig.create(5, 2.0, 60.0)
        
        assert config.max_retries == 5
        assert config.backoff_base == 2.0
        assert config.backoff_max == 60.0
        assert config.backoff == (0.0, 2.0)

    def test_frozen_dataclass(self):
        """RetryConfig should be immutable."""
        config = RetryConfig.create(3, 1.0, 30.0)
        
        with pytest.raises(Exception):  # FrozenInstanceError
            config.max_retries = 5

    def test_default_values_in_create(self):
        """RetryConfig.create should use default values."""
        config = RetryConfig.create(3)
        
        assert config.max_retries == 3
        assert config.backoff_base == 1.0
        assert config.backoff_max == 30.0


class TestGetRetryConfigBasic:
    """Basic unit tests for get_retry_config function."""

    def test_returns_default_when_no_env(self):
        """get_retry_config should return default when no env var is set."""
        category = RetryCategory.HTTP_DEFAULT
        base_key = f"RETRY_{category.value.upper()}"
        
        with env_vars(**{
            f"{base_key}_MAX": None,
            f"{base_key}_BACKOFF_BASE": None,
            f"{base_key}_BACKOFF_MAX": None,
        }):
            result = get_retry_config(category)
            expected = _RETRY_DEFAULTS[category]
            
            assert result.max_retries == expected.max_retries
            assert result.backoff_base == expected.backoff_base
            assert result.backoff_max == expected.backoff_max

    def test_returns_env_max_retries_when_set(self):
        """get_retry_config should use env max_retries when set."""
        category = RetryCategory.HTTP_DEFAULT
        base_key = f"RETRY_{category.value.upper()}"
        
        with env_var(f"{base_key}_MAX", "7"):
            result = get_retry_config(category)
            assert result.max_retries == 7

    def test_returns_env_backoff_base_when_set(self):
        """get_retry_config should use env backoff_base when set."""
        category = RetryCategory.HTTP_DEFAULT
        base_key = f"RETRY_{category.value.upper()}"
        
        with env_var(f"{base_key}_BACKOFF_BASE", "2.5"):
            result = get_retry_config(category)
            assert result.backoff_base == 2.5

    def test_returns_env_backoff_max_when_set(self):
        """get_retry_config should use env backoff_max when set."""
        category = RetryCategory.HTTP_DEFAULT
        base_key = f"RETRY_{category.value.upper()}"
        
        with env_var(f"{base_key}_BACKOFF_MAX", "120.0"):
            result = get_retry_config(category)
            assert result.backoff_max == 120.0

    def test_allows_zero_max_retries(self):
        """get_retry_config should allow zero max_retries (no retries)."""
        category = RetryCategory.HTTP_DEFAULT
        base_key = f"RETRY_{category.value.upper()}"
        
        with env_var(f"{base_key}_MAX", "0"):
            result = get_retry_config(category)
            assert result.max_retries == 0

    @pytest.mark.parametrize("invalid_value", INVALID_INT_VALUES)
    def test_returns_default_max_on_invalid_env(self, invalid_value):
        """get_retry_config should return default max on invalid env value."""
        category = RetryCategory.HTTP_DEFAULT
        base_key = f"RETRY_{category.value.upper()}"
        
        with env_var(f"{base_key}_MAX", invalid_value):
            result = get_retry_config(category)
            expected = _RETRY_DEFAULTS[category]
            assert result.max_retries == expected.max_retries

    @pytest.mark.parametrize("invalid_value", INVALID_FLOAT_VALUES)
    def test_returns_default_backoff_on_invalid_env(self, invalid_value):
        """get_retry_config should return default backoff on invalid env value."""
        category = RetryCategory.HTTP_DEFAULT
        base_key = f"RETRY_{category.value.upper()}"
        
        with env_var(f"{base_key}_BACKOFF_BASE", invalid_value):
            result = get_retry_config(category)
            expected = _RETRY_DEFAULTS[category]
            assert result.backoff_base == expected.backoff_base

    @pytest.mark.parametrize("category", ALL_RETRY_CATEGORIES)
    def test_all_categories_return_valid_config(self, category):
        """All categories should return valid retry configs."""
        base_key = f"RETRY_{category.value.upper()}"
        
        with env_vars(**{
            f"{base_key}_MAX": None,
            f"{base_key}_BACKOFF_BASE": None,
            f"{base_key}_BACKOFF_MAX": None,
        }):
            result = get_retry_config(category)
            
            assert result.max_retries >= 0
            assert result.backoff_base >= 0
            assert result.backoff_max >= 0
            assert isinstance(result.backoff, tuple)
            assert len(result.backoff) == 2


class TestRetryConfigBackoffTuple:
    """Tests for backoff tuple compatibility."""

    def test_backoff_tuple_format(self):
        """Backoff tuple should be (0.0, backoff_base)."""
        config = RetryConfig.create(3, 2.0, 30.0)
        
        assert config.backoff == (0.0, 2.0)

    def test_backoff_tuple_from_env(self):
        """Backoff tuple should reflect env backoff_base."""
        category = RetryCategory.HTTP_DEFAULT
        base_key = f"RETRY_{category.value.upper()}"
        
        with env_var(f"{base_key}_BACKOFF_BASE", "5.0"):
            result = get_retry_config(category)
            assert result.backoff == (0.0, 5.0)


# === Property-Based Tests ===

if HAS_HYPOTHESIS:
    # Strategies
    category_strategy = st.sampled_from(ALL_RETRY_CATEGORIES)
    max_retries_strategy = st.integers(min_value=0, max_value=100)
    backoff_base_strategy = st.floats(
        min_value=0.0, max_value=100.0,
        allow_nan=False, allow_infinity=False
    )
    backoff_max_strategy = st.floats(
        min_value=0.0, max_value=1000.0,
        allow_nan=False, allow_infinity=False
    )

    class TestRetryConfigProperty:
        """Property-based tests for retry configuration.
        
        Feature: hardcoded-config-unification, Property 2: 重试配置获取
        Validates: Requirements 2.3, 2.4, 2.5
        """

        @settings(max_examples=100)
        @given(
            category=category_strategy,
            max_retries=max_retries_strategy,
        )
        def test_env_max_retries_override(
            self, category: RetryCategory, max_retries: int
        ):
            """
            Property 2: 重试配置获取
            
            For any retry category, when a valid max_retries environment
            variable is set, get_retry_config() should use that value.
            
            Validates: Requirements 2.3
            """
            base_key = f"RETRY_{category.value.upper()}"
            with env_var(f"{base_key}_MAX", str(max_retries)):
                result = get_retry_config(category)
                assert result.max_retries == max_retries, \
                    f"Expected max_retries {max_retries}, got {result.max_retries}"

        @settings(max_examples=100)
        @given(
            category=category_strategy,
            backoff_base=backoff_base_strategy,
        )
        def test_env_backoff_base_override(
            self, category: RetryCategory, backoff_base: float
        ):
            """
            Property 2: 重试配置获取
            
            For any retry category, when a valid backoff_base environment
            variable is set, get_retry_config() should use that value.
            
            Validates: Requirements 2.4
            """
            base_key = f"RETRY_{category.value.upper()}"
            with env_var(f"{base_key}_BACKOFF_BASE", str(backoff_base)):
                result = get_retry_config(category)
                assert result.backoff_base == pytest.approx(backoff_base, rel=1e-6), \
                    f"Expected backoff_base {backoff_base}, got {result.backoff_base}"

        @settings(max_examples=100)
        @given(
            category=category_strategy,
            backoff_max=backoff_max_strategy,
        )
        def test_env_backoff_max_override(
            self, category: RetryCategory, backoff_max: float
        ):
            """
            Property 2: 重试配置获取
            
            For any retry category, when a valid backoff_max environment
            variable is set, get_retry_config() should use that value.
            
            Validates: Requirements 2.5
            """
            base_key = f"RETRY_{category.value.upper()}"
            with env_var(f"{base_key}_BACKOFF_MAX", str(backoff_max)):
                result = get_retry_config(category)
                assert result.backoff_max == pytest.approx(backoff_max, rel=1e-6), \
                    f"Expected backoff_max {backoff_max}, got {result.backoff_max}"

        @settings(max_examples=100)
        @given(category=category_strategy)
        def test_no_env_returns_default(self, category: RetryCategory):
            """
            Property 2: 重试配置获取
            
            For any retry category, when no environment variables are set,
            get_retry_config() should return the predefined default values.
            
            Validates: Requirements 2.3, 2.4, 2.5
            """
            base_key = f"RETRY_{category.value.upper()}"
            with env_vars(**{
                f"{base_key}_MAX": None,
                f"{base_key}_BACKOFF_BASE": None,
                f"{base_key}_BACKOFF_MAX": None,
            }):
                result = get_retry_config(category)
                expected = _RETRY_DEFAULTS.get(category, _FALLBACK_RETRY)
                
                assert result.max_retries == expected.max_retries
                assert result.backoff_base == expected.backoff_base
                assert result.backoff_max == expected.backoff_max

        @settings(max_examples=100)
        @given(category=category_strategy)
        def test_config_contains_all_fields(self, category: RetryCategory):
            """
            Property 2: 重试配置获取
            
            For any retry category, get_retry_config() should return a
            config containing max_retries, backoff_base, backoff_max.
            
            Validates: Requirements 2.5
            """
            result = get_retry_config(category)
            
            # Verify all required fields exist and have valid types
            assert hasattr(result, 'max_retries')
            assert hasattr(result, 'backoff_base')
            assert hasattr(result, 'backoff_max')
            assert hasattr(result, 'backoff')
            
            assert isinstance(result.max_retries, int)
            assert isinstance(result.backoff_base, float)
            assert isinstance(result.backoff_max, float)
            assert isinstance(result.backoff, tuple)

        @settings(max_examples=100)
        @given(
            category=category_strategy,
            max_retries=max_retries_strategy,
            backoff_base=backoff_base_strategy,
            backoff_max=backoff_max_strategy,
        )
        def test_all_env_overrides_together(
            self, category: RetryCategory, max_retries: int,
            backoff_base: float, backoff_max: float
        ):
            """
            Property 2: 重试配置获取
            
            For any retry category, when all environment variables are set,
            get_retry_config() should use all those values.
            
            Validates: Requirements 2.3, 2.4, 2.5
            """
            base_key = f"RETRY_{category.value.upper()}"
            with env_vars(**{
                f"{base_key}_MAX": str(max_retries),
                f"{base_key}_BACKOFF_BASE": str(backoff_base),
                f"{base_key}_BACKOFF_MAX": str(backoff_max),
            }):
                result = get_retry_config(category)
                
                assert result.max_retries == max_retries
                assert result.backoff_base == pytest.approx(backoff_base, rel=1e-6)
                assert result.backoff_max == pytest.approx(backoff_max, rel=1e-6)

        @settings(max_examples=100)
        @given(category=category_strategy)
        def test_result_values_non_negative(self, category: RetryCategory):
            """
            Property 2: 重试配置获取
            
            For any retry category, get_retry_config() should always return
            non-negative values for all numeric fields.
            
            Validates: Requirements 2.3, 2.4, 2.5
            """
            base_key = f"RETRY_{category.value.upper()}"
            with env_vars(**{
                f"{base_key}_MAX": None,
                f"{base_key}_BACKOFF_BASE": None,
                f"{base_key}_BACKOFF_MAX": None,
            }):
                result = get_retry_config(category)
                
                assert result.max_retries >= 0, \
                    f"max_retries should be non-negative, got {result.max_retries}"
                assert result.backoff_base >= 0, \
                    f"backoff_base should be non-negative, got {result.backoff_base}"
                assert result.backoff_max >= 0, \
                    f"backoff_max should be non-negative, got {result.backoff_max}"
