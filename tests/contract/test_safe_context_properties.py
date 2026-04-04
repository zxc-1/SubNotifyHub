"""Property tests for safe_context context manager.

**Feature: exception-handling-improvement**
**Property 4: 异常上下文完整性**

**Validates: Requirements 3.1, 3.2, 3.3**
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Type

import pytest

from core.exceptions import (
    ErrorContext,
    SafeContextResult,
    async_safe_context,
    safe_context,
)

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
        def text(*args, **kwargs):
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
        def lists(*args, **kwargs):
            return None

        @staticmethod
        def booleans():
            return None

        @staticmethod
        def none():
            return None

        @staticmethod
        def just(x):
            return None

        @staticmethod
        def dictionaries(*args, **kwargs):
            return None


# === Test Fixtures ===

CATCHABLE_EXCEPTIONS = [
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    RuntimeError,
    AttributeError,
    IOError,
    OSError,
]

DEFAULT_VALUES = [
    None,
    0,
    "",
    [],
    {},
    False,
    "default",
    -1,
    {"error": True},
    ["fallback"],
]

CONTEXT_NAMES = [
    "parse_data",
    "fetch_api",
    "write_file",
    "db_query",
    "validate_input",
    "process_request",
]

STRICT_ENV_VALUES = {"1", "true", "yes", "on"}


def _env_flag_enabled(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in STRICT_ENV_VALUES


def _safe_context_strict_enabled() -> bool:
    return _env_flag_enabled("SAFE_CONTEXT_STRICT")


@pytest.fixture(autouse=True)
def _clear_expected_safe_context_logs(_ci_log_gate, caplog):
    """清理本文件预期产生的 safe_context 日志，避免 CI 日志闸门误伤。"""

    yield

    if _env_flag_enabled("CI_LOG_STRICT"):
        caplog.clear()


def _run_safe_context_failure(
    exc_type: Type[Exception],
    message: str,
    *,
    default=None,
    on_error=None,
    context_name: str = "unknown",
) -> SafeContextResult:
    result: SafeContextResult | None = None

    if _safe_context_strict_enabled():
        with pytest.raises(exc_type):
            with safe_context(
                catch=(exc_type,),
                default=default,
                on_error=on_error,
                context_name=context_name,
            ) as current_result:
                result = current_result
                raise exc_type(message)
    else:
        with safe_context(
            catch=(exc_type,),
            default=default,
            on_error=on_error,
            context_name=context_name,
        ) as current_result:
            result = current_result
            raise exc_type(message)

    assert result is not None
    return result


async def _run_async_safe_context_failure(
    exc_type: Type[Exception],
    message: str,
    *,
    default=None,
    on_error=None,
    context_name: str = "unknown",
) -> SafeContextResult:
    result: SafeContextResult | None = None

    if _safe_context_strict_enabled():
        with pytest.raises(exc_type):
            async with async_safe_context(
                catch=(exc_type,),
                default=default,
                on_error=on_error,
                context_name=context_name,
            ) as current_result:
                result = current_result
                raise exc_type(message)
    else:
        async with async_safe_context(
            catch=(exc_type,),
            default=default,
            on_error=on_error,
            context_name=context_name,
        ) as current_result:
            result = current_result
            raise exc_type(message)

    assert result is not None
    return result


# === Unit Tests ===


class TestSafeContextBasic:
    """Basic unit tests for safe_context."""

    def test_safe_context_catches_exception_returns_default(self):
        """safe_context should catch exception and set default value."""
        result = _run_safe_context_failure(ValueError, "error", default="fallback")

        assert result.value == "fallback"
        assert not result.success
        assert isinstance(result.exception, ValueError)

    def test_safe_context_preserves_value_on_success(self):
        """safe_context should preserve value when no exception."""
        with safe_context(default="fallback") as result:
            result.value = "success"

        assert result.value == "success"
        assert result.success
        assert result.exception is None

    def test_safe_context_catches_only_specified_exceptions(self):
        """safe_context should only catch specified exception types."""
        with pytest.raises(TypeError):
            with safe_context(catch=(ValueError,), default="caught"):
                raise TypeError("not caught")

    def test_safe_context_error_context_is_set(self):
        """safe_context should set error_context when exception occurs."""
        result = _run_safe_context_failure(ValueError, "test error", context_name="test_ctx")

        assert result.error_context is not None
        assert result.error_context.function == "test_ctx"
        assert result.error_context.message == "test error"

    def test_safe_context_without_exception(self):
        """safe_context should have no error_context when no exception."""
        with safe_context(context_name="test_ctx") as result:
            result.value = "ok"

        assert result.error_context is None
        assert result.success


class TestAsyncSafeContext:
    """Tests for async_safe_context."""

    def test_async_safe_context_catches_exception(self):
        """async_safe_context should catch exception."""
        result = asyncio.run(_run_async_safe_context_failure(ValueError, "error", default="fallback"))
        assert result.value == "fallback"
        assert not result.success

    def test_async_safe_context_preserves_value(self):
        """async_safe_context should preserve value on success."""

        async def test():
            async with async_safe_context(default="fallback") as result:
                result.value = "async_success"
            return result

        result = asyncio.run(test())
        assert result.value == "async_success"
        assert result.success


class TestErrorContext:
    """Tests for ErrorContext dataclass."""

    def test_error_context_has_required_fields(self):
        """ErrorContext should have all required fields."""
        ctx = ErrorContext(
            error_id="12345678",
            module="test.module",
            function="test_func",
            category="validation",
            message="test message",
            timestamp=time.time(),
        )

        assert ctx.error_id == "12345678"
        assert ctx.module == "test.module"
        assert ctx.function == "test_func"
        assert ctx.category == "validation"
        assert ctx.message == "test message"
        assert ctx.timestamp > 0

    def test_error_context_to_dict(self):
        """ErrorContext.to_dict should return all fields."""
        ctx = ErrorContext(
            error_id="12345678",
            module="test.module",
            function="test_func",
            category="validation",
            message="test message",
            timestamp=1234567890.0,
            span_id="span123",
            trace_id="trace456",
            extra={"key": "value"},
        )

        d = ctx.to_dict()
        assert d["error_id"] == "12345678"
        assert d["module"] == "test.module"
        assert d["function"] == "test_func"
        assert d["category"] == "validation"
        assert d["message"] == "test message"
        assert d["timestamp"] == 1234567890.0
        assert d["span_id"] == "span123"
        assert d["trace_id"] == "trace456"
        assert d["key"] == "value"


class TestSafeContextCallback:
    """Tests for on_error callback."""

    def test_callback_is_called_on_exception(self):
        """on_error callback should be called when exception occurs."""
        callback_calls = []

        def callback(exc):
            callback_calls.append(exc)

        _run_safe_context_failure(ValueError, "error", on_error=callback)

        assert len(callback_calls) == 1
        assert isinstance(callback_calls[0], ValueError)

    def test_callback_not_called_on_success(self):
        """on_error callback should not be called on success."""
        callback_calls = []

        def callback(exc):
            callback_calls.append(exc)

        with safe_context(on_error=callback) as result:
            result.value = "success"

        assert len(callback_calls) == 0


class TestSafeContextResultContainer:
    """Tests for SafeContextResult container."""

    def test_result_default_value(self):
        """SafeContextResult should use default value."""
        result = SafeContextResult(default="my_default")
        assert result.value == "my_default"
        assert result.success
        assert result.exception is None

    def test_result_value_can_be_set(self):
        """SafeContextResult.value can be set."""
        result = SafeContextResult(default="default")
        result.value = "new_value"
        assert result.value == "new_value"

    def test_result_success_is_true_initially(self):
        """SafeContextResult.success should be True initially."""
        result = SafeContextResult()
        assert result.success


# === Property-Based Tests ===

if HAS_HYPOTHESIS:
    exc_type_strategy = st.sampled_from(CATCHABLE_EXCEPTIONS)
    default_value_strategy = st.sampled_from(DEFAULT_VALUES)
    context_name_strategy = st.sampled_from(CONTEXT_NAMES)
    error_message_strategy = st.text(min_size=1, max_size=50).filter(lambda x: x.strip() and "\x00" not in x)
    extra_context_strategy = st.dictionaries(
        keys=st.text(min_size=1, max_size=10).filter(lambda x: x.isidentifier()),
        values=st.one_of(st.text(max_size=20), st.integers(-100, 100)),
        max_size=3,
    )

    class TestErrorContextIntegrityProperty:
        """Property-based tests for error context integrity.

        Feature: exception-handling-improvement, Property 4: 异常上下文完整性
        Validates: Requirements 3.1, 3.2, 3.3
        """

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
            context_name=context_name_strategy,
        )
        def test_error_context_contains_required_fields(self, exc_type: Type[Exception], msg: str, context_name: str):
            """
            Property 4: 异常上下文完整性

            For any recorded exception, the context should contain:
            - error_id
            - module
            - function
            - category
            - message
            - timestamp

            Validates: Requirements 3.1, 3.2, 3.3
            """
            assume(msg.strip())

            result = _run_safe_context_failure(exc_type, msg, context_name=context_name)

            ctx = result.error_context
            assert ctx is not None, "error_context should be set"

            # 验证必需字段存在
            assert ctx.error_id is not None, "error_id should be set"
            assert ctx.module is not None, "module should be set"
            assert ctx.function is not None, "function should be set"
            assert ctx.category is not None, "category should be set"
            assert ctx.message is not None, "message should be set"
            assert ctx.timestamp is not None, "timestamp should be set"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
            context_name=context_name_strategy,
        )
        def test_error_id_format_is_valid(self, exc_type: Type[Exception], msg: str, context_name: str):
            """
            Property 4: 异常上下文完整性

            For any recorded exception, error_id should be 8 character hex string.

            Validates: Requirements 3.3
            """
            assume(msg.strip())

            result = _run_safe_context_failure(exc_type, msg, context_name=context_name)

            ctx = result.error_context
            assert ctx is not None

            # 验证 error_id 格式
            error_id = ctx.error_id
            assert len(error_id) == 8, f"error_id should be 8 chars, got {len(error_id)}"
            assert all(c in "0123456789abcdef" for c in error_id), f"error_id should be hex, got {error_id}"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
            context_name=context_name_strategy,
        )
        def test_function_name_matches_context_name(self, exc_type: Type[Exception], msg: str, context_name: str):
            """
            Property 4: 异常上下文完整性

            For any recorded exception, function field should match context_name.

            Validates: Requirements 3.1
            """
            assume(msg.strip())

            result = _run_safe_context_failure(exc_type, msg, context_name=context_name)

            ctx = result.error_context
            assert ctx is not None
            assert ctx.function == context_name, f"function should be {context_name}, got {ctx.function}"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
        )
        def test_message_matches_exception_message(self, exc_type: Type[Exception], msg: str):
            """
            Property 4: 异常上下文完整性

            For any recorded exception, message field should match exception message.

            Validates: Requirements 3.1
            """
            assume(msg.strip())
            # KeyError 的 str() 会包含引号
            assume(exc_type is not KeyError)

            result = _run_safe_context_failure(exc_type, msg, context_name="test")

            ctx = result.error_context
            assert ctx is not None
            assert ctx.message == msg, f"message should be '{msg}', got '{ctx.message}'"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
        )
        def test_timestamp_is_recent(self, exc_type: Type[Exception], msg: str):
            """
            Property 4: 异常上下文完整性

            For any recorded exception, timestamp should be recent (within 1 second).

            Validates: Requirements 3.1
            """
            assume(msg.strip())

            before = time.time()
            result = _run_safe_context_failure(exc_type, msg, context_name="test")
            after = time.time()

            ctx = result.error_context
            assert ctx is not None
            assert before <= ctx.timestamp <= after, f"timestamp {ctx.timestamp} should be between {before} and {after}"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
        )
        def test_category_is_valid(self, exc_type: Type[Exception], msg: str):
            """
            Property 4: 异常上下文完整性

            For any recorded exception, category should be a non-empty string.

            Validates: Requirements 3.1
            """
            assume(msg.strip())

            result = _run_safe_context_failure(exc_type, msg, context_name="test")

            ctx = result.error_context
            assert ctx is not None
            assert isinstance(ctx.category, str), "category should be string"
            assert len(ctx.category) > 0, "category should not be empty"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
        )
        def test_error_ids_are_unique(self, exc_type: Type[Exception], msg: str):
            """
            Property 4: 异常上下文完整性

            For multiple exceptions, each should have a unique error_id.

            Validates: Requirements 3.3
            """
            assume(msg.strip())

            error_ids = []
            for _ in range(5):
                result = _run_safe_context_failure(exc_type, msg, context_name="test")
                error_ids.append(result.error_context.error_id)

            assert len(set(error_ids)) == 5, f"All error_ids should be unique, got {error_ids}"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
            context_name=context_name_strategy,
        )
        def test_to_dict_contains_all_fields(self, exc_type: Type[Exception], msg: str, context_name: str):
            """
            Property 4: 异常上下文完整性

            For any ErrorContext, to_dict() should contain all required fields.

            Validates: Requirements 3.1, 3.2
            """
            assume(msg.strip())

            result = _run_safe_context_failure(exc_type, msg, context_name=context_name)

            ctx = result.error_context
            assert ctx is not None

            d = ctx.to_dict()
            required_fields = ["error_id", "module", "function", "category", "message", "timestamp"]
            for field in required_fields:
                assert field in d, f"to_dict should contain {field}"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
            context_name=context_name_strategy,
        )
        def test_async_error_context_integrity(self, exc_type: Type[Exception], msg: str, context_name: str):
            """
            Property 4: 异常上下文完整性（异步版本）

            For any async recorded exception, context should have all required fields.

            Validates: Requirements 3.1, 3.2, 3.3
            """
            assume(msg.strip())
            result = asyncio.run(_run_async_safe_context_failure(exc_type, msg, context_name=context_name))
            ctx = result.error_context

            assert ctx is not None, "error_context should be set"
            assert ctx.error_id is not None, "error_id should be set"
            assert len(ctx.error_id) == 8, "error_id should be 8 chars"
            assert ctx.function == context_name, "function should match context_name"
            assert ctx.timestamp > 0, "timestamp should be positive"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
        )
        def test_no_error_context_on_success(self, exc_type: Type[Exception], msg: str):
            """
            Property 4: 异常上下文完整性

            For any successful execution, error_context should be None.

            Validates: Requirements 3.1
            """
            assume(msg.strip())

            with safe_context(catch=(exc_type,), context_name="test") as result:
                result.value = "success"

            assert result.error_context is None, "error_context should be None on success"
            assert result.success, "success should be True"
            assert result.exception is None, "exception should be None"
