"""Property tests for database configuration.

**Feature: hardcoded-config-unification, Property 4: 数据库配置获取**
**Validates: Requirements 4.3, 4.4**

For any database configuration key, get_db_config() should return the correct
type of value; if valid environment variables are set, they should be used.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Optional

import pytest

import core.runtime_env as runtime_env
import settings.database as database_mod
from settings.all import Settings
from settings.database import (
    _BOOL_KEYS,
    _DB_DEFAULTS,
    _INT_KEYS,
    DBConfig,
    get_db_config,
)
from settings.runtime import bind_settings, reset_settings

try:
    from hypothesis import assume, given, settings
    from hypothesis import strategies as st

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

        @staticmethod
        def booleans():
            return None


# === Test Fixtures ===

# All config keys
ALL_DB_KEYS = list(DBConfig)
INT_DB_KEYS = sorted(_INT_KEYS, key=lambda item: item.value)
BOOL_DB_KEYS = sorted(_BOOL_KEYS, key=lambda item: item.value)

# Invalid values for testing
INVALID_INT_VALUES = [
    "abc",  # non-numeric
    "-1",  # negative
    "1.5",  # float (not int)
    "",  # empty
    "  ",  # whitespace only
    "null",  # string null
    "inf",  # infinity
]

# Truthy values for boolean parsing
TRUTHY_VALUES = ["1", "true", "True", "TRUE", "yes", "Yes", "YES", "on", "On", "ON"]

# Falsy values for boolean parsing
FALSY_VALUES = ["0", "false", "False", "FALSE", "no", "No", "NO", "off", "Off", "OFF", "", "other"]


# === Helper Context Manager ===


@contextmanager
def env_var(key: str, value: Optional[str]):
    """Context manager to temporarily set/unset an environment variable."""
    from settings.runtime import reload_settings

    old_value = os.environ.get(key)
    try:
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value

        reload_settings()
        yield
    finally:
        if old_value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = old_value

        reload_settings()


# === Unit Tests ===


class TestDBConfigEnum:
    """Unit tests for DBConfig enum."""

    def test_all_keys_have_defaults(self):
        """All DB config keys should have default values defined."""
        for key in DBConfig:
            assert key in _DB_DEFAULTS, f"Key {key} should have a default value"

    def test_default_values_are_valid(self):
        """All default values should be valid for their type."""
        for key, value in _DB_DEFAULTS.items():
            if key in _INT_KEYS:
                assert isinstance(value, int), f"Default for {key} should be int"
                assert value >= 0, f"Default for {key} should be non-negative"
            elif key in _BOOL_KEYS:
                assert isinstance(value, bool), f"Default for {key} should be bool"

    def test_key_values_are_strings(self):
        """All key values should be strings (for env var naming)."""
        for key in DBConfig:
            assert isinstance(key.value, str), f"Key {key} value should be string"


class TestGetDBConfigBasic:
    """Basic unit tests for get_db_config function."""

    def test_returns_default_when_no_env(self):
        """get_db_config should return default when no env var is set."""
        for key in DBConfig:
            env_key = f"DB_{key.value.upper()}"
            with env_var(env_key, None):
                result = get_db_config(key)
                expected = _DB_DEFAULTS[key]
                assert result == expected, f"Expected default {expected} for {key}, got {result}"

    def test_returns_env_int_value_when_set(self):
        """get_db_config should return env int value when valid."""
        env_key = f"DB_{DBConfig.CONNECT_TIMEOUT.value.upper()}"
        with env_var(env_key, "60"):
            result = get_db_config(DBConfig.CONNECT_TIMEOUT)
            assert result == 60

    def test_returns_env_bool_value_when_set(self):
        """get_db_config should return env bool value when set."""
        env_key = f"DB_{DBConfig.WAL_MODE.value.upper()}"
        with env_var(env_key, "false"):
            result = get_db_config(DBConfig.WAL_MODE)
            assert result is False

    def test_allows_zero_for_int_keys(self):
        """get_db_config should allow zero for int keys."""
        env_key = f"DB_{DBConfig.RETRY_COUNT.value.upper()}"
        with env_var(env_key, "0"):
            result = get_db_config(DBConfig.RETRY_COUNT)
            assert result == 0

    @pytest.mark.parametrize("invalid_value", INVALID_INT_VALUES)
    def test_returns_default_on_invalid_int_env(self, invalid_value):
        """get_db_config should return default on invalid int env value."""
        env_key = f"DB_{DBConfig.CONNECT_TIMEOUT.value.upper()}"
        with env_var(env_key, invalid_value):
            result = get_db_config(DBConfig.CONNECT_TIMEOUT)
            expected = _DB_DEFAULTS[DBConfig.CONNECT_TIMEOUT]
            assert result == expected

    def test_invalid_busy_timeout_warns_with_parse_context(self, monkeypatch: pytest.MonkeyPatch):
        """Invalid DB_BUSY_TIMEOUT should expose parse context when falling back."""

        class _Recorder:
            def __init__(self) -> None:
                self.events: list[dict[str, object]] = []

            def warn_once(self, message: str, **kwargs: object) -> None:
                self.events.append({"message": message, "kwargs": kwargs})

        recorder = _Recorder()
        monkeypatch.setattr(database_mod, "biz", recorder)

        with env_var("DB_BUSY_TIMEOUT", "not-a-number"):
            result = get_db_config(DBConfig.BUSY_TIMEOUT)

        assert result == _DB_DEFAULTS[DBConfig.BUSY_TIMEOUT]
        assert len(recorder.events) == 1
        event = recorder.events[0]
        assert "读取数据库配置失败" in str(event["message"])
        assert event["kwargs"]["环境变量"] == "DB_BUSY_TIMEOUT"
        assert event["kwargs"]["无效值"] == "not-a-number"
        assert "invalid literal" in str(event["kwargs"]["解析错误"])
        assert event["kwargs"]["回退值"] == _DB_DEFAULTS[DBConfig.BUSY_TIMEOUT]

    @pytest.mark.parametrize("invalid_value", ["", "   "])
    def test_blank_busy_timeout_warns_with_parse_context(self, monkeypatch: pytest.MonkeyPatch, invalid_value: str):
        """Blank DB_BUSY_TIMEOUT should still be observable when explicitly configured."""

        class _Recorder:
            def __init__(self) -> None:
                self.events: list[dict[str, object]] = []

            def warn_once(self, message: str, **kwargs: object) -> None:
                self.events.append({"message": message, "kwargs": kwargs})

        recorder = _Recorder()
        monkeypatch.setattr(database_mod, "biz", recorder)

        with env_var("DB_BUSY_TIMEOUT", invalid_value):
            result = get_db_config(DBConfig.BUSY_TIMEOUT)

        assert result == _DB_DEFAULTS[DBConfig.BUSY_TIMEOUT]
        assert len(recorder.events) == 1
        event = recorder.events[0]
        assert event["kwargs"]["环境变量"] == "DB_BUSY_TIMEOUT"
        assert event["kwargs"]["无效值"] == invalid_value
        assert event["kwargs"]["解析错误"] == "empty value"
        assert event["kwargs"]["回退值"] == _DB_DEFAULTS[DBConfig.BUSY_TIMEOUT]

    def test_injected_settings_take_precedence_over_dotenv_raw_value(self, tmp_path, monkeypatch: pytest.MonkeyPatch):
        """Raw .env reads are diagnostic only and must not override injected Settings."""
        env_path = tmp_path / ".env"
        env_path.write_text("DB_BUSY_TIMEOUT=12345\n", encoding="utf-8")
        monkeypatch.setattr(runtime_env, "get_env_path", lambda: env_path)

        settings = Settings(DB_BUSY_TIMEOUT=6789)
        token = bind_settings(settings)
        try:
            result = get_db_config(DBConfig.BUSY_TIMEOUT)
        finally:
            reset_settings(token)

        assert result == 6789

    def test_injected_bool_settings_take_precedence_over_dotenv_raw_value(self, tmp_path, monkeypatch: pytest.MonkeyPatch):
        """Raw .env bool values must not override injected Settings."""
        env_path = tmp_path / ".env"
        env_path.write_text("DB_WAL_MODE=false\n", encoding="utf-8")
        monkeypatch.setattr(runtime_env, "get_env_path", lambda: env_path)

        settings = Settings(DB_WAL_MODE=True)
        token = bind_settings(settings)
        try:
            result = get_db_config(DBConfig.WAL_MODE)
        finally:
            reset_settings(token)

        assert result is True

    def test_injected_settings_take_precedence_over_process_env_raw_value(self):
        settings = Settings(DB_BUSY_TIMEOUT=6789)
        token = bind_settings(settings)
        try:
            with env_var("DB_BUSY_TIMEOUT", "12345"):
                result = get_db_config(DBConfig.BUSY_TIMEOUT)
        finally:
            reset_settings(token)

        assert result == 6789

    def test_injected_bool_settings_take_precedence_over_process_env_raw_value(self):
        settings = Settings(DB_WAL_MODE=True)
        token = bind_settings(settings)
        try:
            with env_var("DB_WAL_MODE", "false"):
                result = get_db_config(DBConfig.WAL_MODE)
        finally:
            reset_settings(token)

        assert result is True

    @pytest.mark.parametrize("truthy_value", TRUTHY_VALUES)
    def test_recognizes_truthy_values(self, truthy_value):
        """get_db_config should recognize truthy values for bool keys."""
        env_key = f"DB_{DBConfig.WAL_MODE.value.upper()}"
        with env_var(env_key, truthy_value):
            result = get_db_config(DBConfig.WAL_MODE)
            assert result is True

    @pytest.mark.parametrize("falsy_value", FALSY_VALUES)
    def test_recognizes_falsy_values(self, falsy_value):
        """get_db_config should recognize falsy values for bool keys."""
        env_key = f"DB_{DBConfig.WAL_MODE.value.upper()}"
        with env_var(env_key, falsy_value):
            result = get_db_config(DBConfig.WAL_MODE)
            assert result is False


class TestDBConfigTypes:
    """Tests for type correctness of returned values."""

    @pytest.mark.parametrize("key", INT_DB_KEYS)
    def test_int_keys_return_int(self, key):
        """Integer keys should return int values."""
        env_key = f"DB_{key.value.upper()}"
        with env_var(env_key, None):
            result = get_db_config(key)
            assert isinstance(result, int), f"Key {key} should return int, got {type(result).__name__}"

    @pytest.mark.parametrize("key", BOOL_DB_KEYS)
    def test_bool_keys_return_bool(self, key):
        """Boolean keys should return bool values."""
        env_key = f"DB_{key.value.upper()}"
        with env_var(env_key, None):
            result = get_db_config(key)
            assert isinstance(result, bool), f"Key {key} should return bool, got {type(result).__name__}"


# === Property-Based Tests ===

if HAS_HYPOTHESIS:
    # Strategies
    int_key_strategy = st.sampled_from(INT_DB_KEYS)
    bool_key_strategy = st.sampled_from(BOOL_DB_KEYS)
    all_key_strategy = st.sampled_from(ALL_DB_KEYS)
    non_negative_int_strategy = st.integers(min_value=0, max_value=1000000)
    bool_strategy = st.booleans()

    class TestDBConfigProperty:
        """Property-based tests for database configuration.

        Feature: hardcoded-config-unification, Property 4: 数据库配置获取
        Validates: Requirements 4.3, 4.4
        """

        @settings(max_examples=100)
        @given(
            key=int_key_strategy,
            value=non_negative_int_strategy,
        )
        def test_env_int_override(self, key: DBConfig, value: int):
            """
            Property 4: 数据库配置获取

            For any integer DB config key, when a valid non-negative
            environment variable is set, get_db_config() should return
            that value as an integer.

            Validates: Requirements 4.3
            """
            env_key = f"DB_{key.value.upper()}"
            with env_var(env_key, str(value)):
                result = get_db_config(key)
                assert result == value, f"Expected {value}, got {result}"
                assert isinstance(result, int), f"Result should be int, got {type(result).__name__}"

        @settings(max_examples=100)
        @given(
            key=bool_key_strategy,
            value=bool_strategy,
        )
        def test_env_bool_override(self, key: DBConfig, value: bool):
            """
            Property 4: 数据库配置获取

            For any boolean DB config key, when an environment variable
            is set, get_db_config() should return the parsed boolean value.

            Validates: Requirements 4.3
            """
            env_key = f"DB_{key.value.upper()}"
            env_value = "true" if value else "false"
            with env_var(env_key, env_value):
                result = get_db_config(key)
                assert result == value, f"Expected {value}, got {result}"
                assert isinstance(result, bool), f"Result should be bool, got {type(result).__name__}"

        @settings(max_examples=100)
        @given(key=all_key_strategy)
        def test_no_env_returns_default(self, key: DBConfig):
            """
            Property 4: 数据库配置获取

            For any DB config key, when no environment variable is set,
            get_db_config() should return the predefined default value.

            Validates: Requirements 4.4
            """
            env_key = f"DB_{key.value.upper()}"
            with env_var(env_key, None):
                result = get_db_config(key)
                expected = _DB_DEFAULTS[key]
                assert result == expected, f"Expected default {expected}, got {result}"

        @settings(max_examples=100)
        @given(key=int_key_strategy)
        def test_int_keys_return_correct_type(self, key: DBConfig):
            """
            Property 4: 数据库配置获取

            For any integer DB config key, get_db_config() should always
            return an integer value.

            Validates: Requirements 4.3, 4.4
            """
            env_key = f"DB_{key.value.upper()}"
            with env_var(env_key, None):
                result = get_db_config(key)
                assert isinstance(result, int), f"Key {key} should return int, got {type(result).__name__}"
                assert result >= 0, f"Key {key} should return non-negative, got {result}"

        @settings(max_examples=100)
        @given(key=bool_key_strategy)
        def test_bool_keys_return_correct_type(self, key: DBConfig):
            """
            Property 4: 数据库配置获取

            For any boolean DB config key, get_db_config() should always
            return a boolean value.

            Validates: Requirements 4.3, 4.4
            """
            env_key = f"DB_{key.value.upper()}"
            with env_var(env_key, None):
                result = get_db_config(key)
                assert isinstance(result, bool), f"Key {key} should return bool, got {type(result).__name__}"

        @settings(max_examples=100)
        @given(
            key=int_key_strategy,
            invalid_value=st.sampled_from(INVALID_INT_VALUES),
        )
        def test_invalid_int_returns_default(self, key: DBConfig, invalid_value: str):
            """
            Property 4: 数据库配置获取

            For any integer DB config key, when an invalid environment
            variable is set, get_db_config() should return the default
            value without raising an exception.

            Validates: Requirements 4.3, 4.4
            """
            env_key = f"DB_{key.value.upper()}"
            with env_var(env_key, invalid_value):
                # Should not raise
                result = get_db_config(key)
                expected = _DB_DEFAULTS[key]
                assert result == expected, f"Expected default {expected} for invalid '{invalid_value}', got {result}"
