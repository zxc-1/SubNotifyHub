"""Property tests for env parsing robustness.

**Feature: config-cleanup, Property 3: Env Parsing Robustness**
**Validates: Requirements 4.3, 4.4**

For any invalid environment variable value (non-numeric string for int/float,
malformed input), the env_* functions SHALL return the default value without
raising an exception.
"""
from __future__ import annotations

import pytest

from core.env_utils import env_int, env_float, env_bool, env_str


# === Property 3: Env Parsing Robustness ===


class TestEnvIntRobustness:
    """env_int returns default on invalid input without raising."""

    @pytest.mark.parametrize("invalid_value", [
        "abc",           # non-numeric
        "12.34.56",      # malformed
        "",              # empty
        "  ",            # whitespace only
        "null",          # string null
        "None",          # string None
        "1e999999",      # overflow
        "0x10",          # hex (not supported)
        "1,000",         # comma-separated
        # Note: "1_000" is valid in Python 3 (underscore-separated numbers)
        "inf",           # infinity
        "-inf",          # negative infinity
        "nan",           # not a number
    ])
    def test_env_int_returns_default_on_invalid(self, invalid_value, monkeypatch):
        """Property 3: Env parsing robustness for int."""
        monkeypatch.setenv("TEST_INT", invalid_value)
        result = env_int("TEST_INT", default=42)
        assert result == 42

    def test_env_int_returns_default_on_missing(self, monkeypatch):
        """env_int returns default when env var is not set."""
        monkeypatch.delenv("TEST_INT_MISSING", raising=False)
        result = env_int("TEST_INT_MISSING", default=99)
        assert result == 99

    def test_env_int_parses_valid_values(self, monkeypatch):
        """env_int correctly parses valid integer strings."""
        monkeypatch.setenv("TEST_INT", "123")
        assert env_int("TEST_INT", default=0) == 123

        monkeypatch.setenv("TEST_INT", "-456")
        assert env_int("TEST_INT", default=0) == -456

        monkeypatch.setenv("TEST_INT", "  789  ")
        assert env_int("TEST_INT", default=0) == 789


class TestEnvFloatRobustness:
    """env_float returns default on invalid input without raising."""

    @pytest.mark.parametrize("invalid_value", [
        "abc",           # non-numeric
        "12.34.56.78",   # malformed
        "",              # empty
        "  ",            # whitespace only
        "null",          # string null
        "None",          # string None
        "1,234.56",      # comma-separated
    ])
    def test_env_float_returns_default_on_invalid(self, invalid_value, monkeypatch):
        """Property 3: Env parsing robustness for float."""
        monkeypatch.setenv("TEST_FLOAT", invalid_value)
        result = env_float("TEST_FLOAT", default=3.14)
        assert result == 3.14

    def test_env_float_returns_default_on_missing(self, monkeypatch):
        """env_float returns default when env var is not set."""
        monkeypatch.delenv("TEST_FLOAT_MISSING", raising=False)
        result = env_float("TEST_FLOAT_MISSING", default=2.71)
        assert result == 2.71

    def test_env_float_parses_valid_values(self, monkeypatch):
        """env_float correctly parses valid float strings."""
        monkeypatch.setenv("TEST_FLOAT", "3.14159")
        assert env_float("TEST_FLOAT", default=0.0) == pytest.approx(3.14159)

        monkeypatch.setenv("TEST_FLOAT", "-2.5")
        assert env_float("TEST_FLOAT", default=0.0) == pytest.approx(-2.5)

        monkeypatch.setenv("TEST_FLOAT", "  1.5  ")
        assert env_float("TEST_FLOAT", default=0.0) == pytest.approx(1.5)


class TestEnvBoolRobustness:
    """env_bool returns default on unrecognized input without raising."""

    @pytest.mark.parametrize("invalid_value", [
        "maybe",         # unrecognized
        "2",             # numeric but not 0/1
        "yep",           # similar to yes but not recognized
        "nope",          # similar to no but not recognized
        "null",          # string null
        "None",          # string None
        "TRUE!",         # with punctuation
    ])
    def test_env_bool_returns_default_on_invalid(self, invalid_value, monkeypatch):
        """Property 3: Env parsing robustness for bool."""
        monkeypatch.setenv("TEST_BOOL", invalid_value)
        # Test with default=True
        assert env_bool("TEST_BOOL", default=True) is True
        # Test with default=False
        assert env_bool("TEST_BOOL", default=False) is False

    @pytest.mark.parametrize("truthy_value", ["1", "true", "True", "TRUE", "yes", "Yes", "YES", "on", "On", "ON"])
    def test_env_bool_recognizes_truthy(self, truthy_value, monkeypatch):
        """env_bool correctly parses truthy values."""
        monkeypatch.setenv("TEST_BOOL", truthy_value)
        assert env_bool("TEST_BOOL", default=False) is True

    @pytest.mark.parametrize("falsy_value", ["0", "false", "False", "FALSE", "no", "No", "NO", "off", "Off", "OFF", ""])
    def test_env_bool_recognizes_falsy(self, falsy_value, monkeypatch):
        """env_bool correctly parses falsy values."""
        monkeypatch.setenv("TEST_BOOL", falsy_value)
        assert env_bool("TEST_BOOL", default=True) is False

    def test_env_bool_returns_default_on_missing(self, monkeypatch):
        """env_bool returns default when env var is not set."""
        monkeypatch.delenv("TEST_BOOL_MISSING", raising=False)
        assert env_bool("TEST_BOOL_MISSING", default=True) is True
        assert env_bool("TEST_BOOL_MISSING", default=False) is False


class TestEnvStrRobustness:
    """env_str returns default on empty/missing input."""

    def test_env_str_returns_default_on_empty(self, monkeypatch):
        """env_str returns default when env var is empty."""
        monkeypatch.setenv("TEST_STR", "")
        result = env_str("TEST_STR", default="fallback")
        assert result == "fallback"

    def test_env_str_returns_default_on_missing(self, monkeypatch):
        """env_str returns default when env var is not set."""
        monkeypatch.delenv("TEST_STR_MISSING", raising=False)
        result = env_str("TEST_STR_MISSING", default="default_value")
        assert result == "default_value"

    def test_env_str_returns_value_when_set(self, monkeypatch):
        """env_str returns the actual value when set."""
        monkeypatch.setenv("TEST_STR", "hello world")
        result = env_str("TEST_STR", default="fallback")
        assert result == "hello world"

    def test_env_str_preserves_whitespace(self, monkeypatch):
        """env_str preserves leading/trailing whitespace."""
        monkeypatch.setenv("TEST_STR", "  spaced  ")
        result = env_str("TEST_STR", default="fallback")
        assert result == "  spaced  "
