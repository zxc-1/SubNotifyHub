"""Property tests for safe_call decorator.

**Feature: exception-handling-improvement**
**Property 1: safe_call 装饰器异常捕获**
**Property 2: safe_call 装饰器日志完整性**
**Property 10: 回调函数调用**

**Validates: Requirements 1.1, 1.3, 1.4, 1.5, 1.6, 3.1, 3.3**
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, List, Optional, Tuple, Type
from unittest.mock import MagicMock, patch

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


from core.exceptions import safe_call, _generate_error_id, _get_function_info


# === Test Fixtures ===

# 可捕获的异常类型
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

# 默认返回值选项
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


# === Helper Functions ===

def create_raising_function(exc_type: Type[Exception], msg: str) -> Callable[[], None]:
    """创建一个抛出指定异常的函数。"""
    def raising_func() -> None:
        raise exc_type(msg)
    return raising_func


def create_async_raising_function(exc_type: Type[Exception], msg: str) -> Callable[[], Any]:
    """创建一个抛出指定异常的异步函数。"""
    async def async_raising_func() -> None:
        raise exc_type(msg)
    return async_raising_func


def create_successful_function(return_value: Any) -> Callable[[], Any]:
    """创建一个返回指定值的函数。"""
    def successful_func() -> Any:
        return return_value
    return successful_func


def create_async_successful_function(return_value: Any) -> Callable[[], Any]:
    """创建一个返回指定值的异步函数。"""
    async def async_successful_func() -> Any:
        return return_value
    return async_successful_func


# === Unit Tests ===

class TestSafeCallBasic:
    """Basic unit tests for safe_call decorator."""

    def test_safe_call_catches_exception_and_returns_default(self):
        """safe_call should catch exception and return default value."""
        @safe_call(default="fallback")
        def risky():
            raise ValueError("error")
        
        result = risky()
        assert result == "fallback"

    def test_safe_call_returns_function_result_on_success(self):
        """safe_call should return function result when no exception."""
        @safe_call(default="fallback")
        def safe():
            return "success"
        
        result = safe()
        assert result == "success"

    def test_safe_call_catches_only_specified_exceptions(self):
        """safe_call should only catch specified exception types."""
        @safe_call(catch=(ValueError,), default="caught")
        def risky():
            raise TypeError("not caught")
        
        with pytest.raises(TypeError):
            risky()

    def test_safe_call_catches_specified_exception(self):
        """safe_call should catch specified exception type."""
        @safe_call(catch=(ValueError,), default="caught")
        def risky():
            raise ValueError("caught")
        
        result = risky()
        assert result == "caught"

    def test_safe_call_without_parentheses(self):
        """safe_call should work without parentheses."""
        @safe_call
        def risky():
            raise ValueError("error")
        
        result = risky()
        assert result is None  # default is None

    def test_safe_call_preserves_function_metadata(self):
        """safe_call should preserve function name and docstring."""
        @safe_call
        def my_function():
            """My docstring."""
            pass
        
        assert my_function.__name__ == "my_function"
        assert my_function.__doc__ == "My docstring."


class TestSafeCallAsync:
    """Tests for async function support."""

    def test_safe_call_async_catches_exception(self):
        """safe_call should catch exception in async function."""
        import asyncio
        
        @safe_call(default="fallback")
        async def async_risky():
            raise ValueError("error")
        
        result = asyncio.run(async_risky())
        assert result == "fallback"

    def test_safe_call_async_returns_result_on_success(self):
        """safe_call should return result from async function."""
        import asyncio
        
        @safe_call(default="fallback")
        async def async_safe():
            return "success"
        
        result = asyncio.run(async_safe())
        assert result == "success"

    def test_safe_call_async_catches_only_specified(self):
        """safe_call should only catch specified exceptions in async."""
        import asyncio
        
        @safe_call(catch=(ValueError,), default="caught")
        async def async_risky():
            raise TypeError("not caught")
        
        with pytest.raises(TypeError):
            asyncio.run(async_risky())


class TestSafeCallCallback:
    """Tests for on_error callback."""

    def test_on_error_callback_is_called(self):
        """on_error callback should be called when exception occurs."""
        callback_called = []
        
        def callback(exc):
            callback_called.append(exc)
        
        @safe_call(on_error=callback)
        def risky():
            raise ValueError("error")
        
        risky()
        assert len(callback_called) == 1
        assert isinstance(callback_called[0], ValueError)

    def test_on_error_callback_receives_exception(self):
        """on_error callback should receive the caught exception."""
        received_exc = []
        
        def callback(exc):
            received_exc.append(exc)
        
        @safe_call(on_error=callback)
        def risky():
            raise ValueError("specific error")
        
        risky()
        assert len(received_exc) == 1
        assert str(received_exc[0]) == "specific error"

    def test_on_error_callback_not_called_on_success(self):
        """on_error callback should not be called when no exception."""
        callback_called = []
        
        def callback(exc):
            callback_called.append(exc)
        
        @safe_call(on_error=callback)
        def safe():
            return "success"
        
        safe()
        assert len(callback_called) == 0

    def test_callback_exception_does_not_propagate(self):
        """Exception in callback should not propagate."""
        def bad_callback(exc):
            raise RuntimeError("callback error")
        
        @safe_call(on_error=bad_callback, default="fallback")
        def risky():
            raise ValueError("error")
        
        # Should not raise, callback error is logged but not propagated
        result = risky()
        assert result == "fallback"


class TestSafeCallLogging:
    """Tests for logging behavior."""

    def test_exception_is_logged(self):
        """Exception should be logged with context."""
        with patch('core.exceptions.safe_call._logger') as mock_logger:
            @safe_call
            def risky():
                raise ValueError("test error")
            
            risky()
            
            # 验证 fail 方法被调用
            assert mock_logger.fail.called or mock_logger.warn.called

    def test_log_includes_error_id(self):
        """Log should include error_id."""
        logged_messages = []
        
        with patch('core.exceptions.safe_call._logger') as mock_logger:
            def capture_fail(msg, **kwargs):
                logged_messages.append((msg, kwargs))
            mock_logger.fail.side_effect = capture_fail
            
            @safe_call
            def risky():
                raise ValueError("test error")
            
            risky()
            
            assert len(logged_messages) > 0
            msg, kwargs = logged_messages[0]
            assert "error_id" in kwargs


# === Property-Based Tests ===

if HAS_HYPOTHESIS:
    # Strategies
    exc_type_strategy = st.sampled_from(CATCHABLE_EXCEPTIONS)
    default_value_strategy = st.sampled_from(DEFAULT_VALUES)
    error_message_strategy = st.text(min_size=1, max_size=50).filter(
        lambda x: x.strip() and '\x00' not in x
    )
    return_value_strategy = st.one_of(
        st.none(),
        st.integers(min_value=-1000, max_value=1000),
        st.text(min_size=0, max_size=20),
        st.lists(st.integers(), max_size=5),
    )

    class TestSafeCallExceptionCaptureProperty:
        """Property-based tests for exception capture.
        
        Feature: exception-handling-improvement, Property 1: safe_call 装饰器异常捕获
        Validates: Requirements 1.1, 1.4, 1.5
        """

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
            default=default_value_strategy,
        )
        def test_safe_call_catches_exception_returns_default(
            self, exc_type: Type[Exception], msg: str, default: Any
        ):
            """
            Property 1: safe_call 装饰器异常捕获
            
            For any function and specified exception type, when the function
            raises that exception type, the decorator should catch it and
            return the configured default value.
            
            Validates: Requirements 1.1, 1.4, 1.5
            """
            assume(msg.strip())
            
            # 创建抛出异常的函数
            @safe_call(catch=(exc_type,), default=default)
            def risky_func():
                raise exc_type(msg)
            
            # 执行并验证
            result = risky_func()
            
            # 验证返回默认值
            assert result == default, \
                f"Expected default {default!r}, got {result!r}"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
        )
        def test_safe_call_does_not_catch_unspecified_exceptions(
            self, exc_type: Type[Exception], msg: str
        ):
            """
            Property 1: safe_call 装饰器异常捕获
            
            For any function, when it raises an exception type NOT in the
            catch tuple, the decorator should let the exception propagate.
            
            Validates: Requirements 1.4
            """
            assume(msg.strip())
            
            # 选择一个不同的异常类型来捕获
            other_exceptions = [e for e in CATCHABLE_EXCEPTIONS if e != exc_type]
            assume(len(other_exceptions) > 0)
            catch_type = other_exceptions[0]
            
            @safe_call(catch=(catch_type,), default="should not return")
            def risky_func():
                raise exc_type(msg)
            
            # 应该抛出异常
            with pytest.raises(exc_type):
                risky_func()

        @settings(max_examples=100)
        @given(return_value=return_value_strategy)
        def test_safe_call_returns_function_result_on_success(self, return_value: Any):
            """
            Property 1: safe_call 装饰器异常捕获
            
            For any function that completes successfully, the decorator
            should return the function's actual return value, not the default.
            
            Validates: Requirements 1.1
            """
            @safe_call(default="should not return this")
            def successful_func():
                return return_value
            
            result = successful_func()
            
            # 验证返回实际值
            assert result == return_value, \
                f"Expected {return_value!r}, got {result!r}"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
            default=default_value_strategy,
        )
        def test_safe_call_async_catches_exception_returns_default(
            self, exc_type: Type[Exception], msg: str, default: Any
        ):
            """
            Property 1: safe_call 装饰器异常捕获（异步版本）
            
            For any async function and specified exception type, when the
            function raises that exception type, the decorator should catch
            it and return the configured default value.
            
            Validates: Requirements 1.1, 1.4, 1.5
            """
            assume(msg.strip())
            
            @safe_call(catch=(exc_type,), default=default)
            async def async_risky_func():
                raise exc_type(msg)
            
            # 执行异步函数 - 使用 asyncio.run() 替代 get_event_loop()
            import asyncio
            result = asyncio.run(async_risky_func())
            
            # 验证返回默认值
            assert result == default, \
                f"Expected default {default!r}, got {result!r}"



    class TestSafeCallLogIntegrityProperty:
        """Property-based tests for log integrity.
        
        Feature: exception-handling-improvement, Property 2: safe_call 装饰器日志完整性
        Validates: Requirements 1.3, 3.1, 3.3
        """

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
        )
        def test_log_contains_required_fields(
            self, exc_type: Type[Exception], msg: str
        ):
            """
            Property 2: safe_call 装饰器日志完整性
            
            For any caught exception, the log output should contain:
            - module name
            - function name
            - error_id
            - exception message
            
            Validates: Requirements 1.3, 3.1, 3.3
            """
            assume(msg.strip())
            
            logged_data = []
            
            # 捕获日志输出
            with patch('core.exceptions.safe_call._logger') as mock_logger:
                def capture_fail(log_msg, **kwargs):
                    logged_data.append({
                        'msg': log_msg,
                        'kwargs': kwargs,
                    })
                mock_logger.fail.side_effect = capture_fail
                
                @safe_call(catch=(exc_type,))
                def test_function():
                    raise exc_type(msg)
                
                test_function()
            
            # 验证日志被记录
            assert len(logged_data) > 0, "Exception should be logged"
            
            log_entry = logged_data[0]
            log_msg = log_entry['msg']
            log_kwargs = log_entry['kwargs']
            
            # 验证日志消息包含必要信息
            assert 'error_id' in log_kwargs, "Log should contain error_id"
            assert 'module' in log_kwargs, "Log should contain module"
            assert 'function' in log_kwargs, "Log should contain function"
            assert 'category' in log_kwargs, "Log should contain category"
            
            # 验证 error_id 格式（8 字符十六进制）
            error_id = log_kwargs['error_id']
            assert len(error_id) == 8, f"error_id should be 8 chars, got {len(error_id)}"
            assert all(c in '0123456789abcdef' for c in error_id), \
                f"error_id should be hex, got {error_id}"
            
            # 验证函数名在日志中
            assert 'test_function' in log_kwargs['function'], \
                f"Function name should be in log, got {log_kwargs['function']}"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
        )
        def test_log_error_id_is_unique(
            self, exc_type: Type[Exception], msg: str
        ):
            """
            Property 2: safe_call 装饰器日志完整性
            
            For multiple exception occurrences, each should have a unique error_id.
            
            Validates: Requirements 3.3
            """
            assume(msg.strip())
            
            error_ids = []
            
            with patch('core.exceptions.safe_call._logger') as mock_logger:
                def capture_fail(log_msg, **kwargs):
                    if 'error_id' in kwargs:
                        error_ids.append(kwargs['error_id'])
                mock_logger.fail.side_effect = capture_fail
                
                @safe_call(catch=(exc_type,))
                def test_function():
                    raise exc_type(msg)
                
                # 调用多次
                for _ in range(5):
                    test_function()
            
            # 验证每次调用都有唯一的 error_id
            assert len(error_ids) == 5, f"Expected 5 error_ids, got {len(error_ids)}"
            assert len(set(error_ids)) == 5, \
                f"All error_ids should be unique, got {error_ids}"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
        )
        def test_log_contains_exception_type(
            self, exc_type: Type[Exception], msg: str
        ):
            """
            Property 2: safe_call 装饰器日志完整性
            
            For any caught exception, the log should contain the exception type name.
            
            Validates: Requirements 1.3
            """
            assume(msg.strip())
            
            logged_data = []
            
            with patch('core.exceptions.safe_call._logger') as mock_logger:
                def capture_fail(log_msg, **kwargs):
                    logged_data.append({
                        'msg': log_msg,
                        'kwargs': kwargs,
                    })
                mock_logger.fail.side_effect = capture_fail
                
                @safe_call(catch=(exc_type,))
                def test_function():
                    raise exc_type(msg)
                
                test_function()
            
            assert len(logged_data) > 0, "Exception should be logged"
            
            log_entry = logged_data[0]
            log_msg = log_entry['msg']
            log_kwargs = log_entry['kwargs']
            
            # 验证异常类型在日志中
            assert 'exc_type' in log_kwargs, "Log should contain exc_type"
            assert log_kwargs['exc_type'] == exc_type.__name__, \
                f"exc_type should be {exc_type.__name__}, got {log_kwargs['exc_type']}"
            
            # 验证异常类型名也在消息中
            assert exc_type.__name__ in log_msg, \
                f"Exception type {exc_type.__name__} should be in log message"


    class TestSafeCallCallbackProperty:
        """Property-based tests for callback function.
        
        Feature: exception-handling-improvement, Property 10: 回调函数调用
        Validates: Requirements 1.6
        """

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
        )
        def test_callback_is_called_on_exception(
            self, exc_type: Type[Exception], msg: str
        ):
            """
            Property 10: 回调函数调用
            
            For any safe_call with on_error callback configured, when an
            exception occurs, the callback should be called.
            
            Validates: Requirements 1.6
            """
            assume(msg.strip())
            
            callback_calls = []
            
            def callback(exc):
                callback_calls.append(exc)
            
            @safe_call(catch=(exc_type,), on_error=callback)
            def test_function():
                raise exc_type(msg)
            
            test_function()
            
            # 验证回调被调用
            assert len(callback_calls) == 1, \
                f"Callback should be called once, got {len(callback_calls)} calls"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
        )
        def test_callback_receives_exception_object(
            self, exc_type: Type[Exception], msg: str
        ):
            """
            Property 10: 回调函数调用
            
            For any safe_call with on_error callback, the callback should
            receive the actual exception object that was caught.
            
            Validates: Requirements 1.6
            """
            assume(msg.strip())
            # KeyError 的 str() 会包含引号，跳过它
            assume(exc_type != KeyError)
            
            received_exceptions = []
            
            def callback(exc):
                received_exceptions.append(exc)
            
            @safe_call(catch=(exc_type,), on_error=callback)
            def test_function():
                raise exc_type(msg)
            
            test_function()
            
            # 验证回调接收到正确的异常
            assert len(received_exceptions) == 1
            received = received_exceptions[0]
            
            assert isinstance(received, exc_type), \
                f"Callback should receive {exc_type.__name__}, got {type(received).__name__}"
            assert str(received) == msg, \
                f"Exception message should be '{msg}', got '{str(received)}'"

        @settings(max_examples=100)
        @given(return_value=return_value_strategy)
        def test_callback_not_called_on_success(self, return_value: Any):
            """
            Property 10: 回调函数调用
            
            For any safe_call with on_error callback, when the function
            succeeds, the callback should NOT be called.
            
            Validates: Requirements 1.6
            """
            callback_calls = []
            
            def callback(exc):
                callback_calls.append(exc)
            
            @safe_call(on_error=callback)
            def test_function():
                return return_value
            
            result = test_function()
            
            # 验证回调未被调用
            assert len(callback_calls) == 0, \
                f"Callback should not be called on success, got {len(callback_calls)} calls"
            
            # 验证返回值正确
            assert result == return_value

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
            default=default_value_strategy,
        )
        def test_callback_exception_does_not_affect_return(
            self, exc_type: Type[Exception], msg: str, default: Any
        ):
            """
            Property 10: 回调函数调用
            
            For any safe_call with on_error callback that raises an exception,
            the callback exception should not affect the return value.
            
            Validates: Requirements 1.6
            """
            assume(msg.strip())
            
            def bad_callback(exc):
                raise RuntimeError("callback error")
            
            @safe_call(catch=(exc_type,), on_error=bad_callback, default=default)
            def test_function():
                raise exc_type(msg)
            
            # 即使回调抛出异常，也应该返回默认值
            result = test_function()
            
            assert result == default, \
                f"Should return default {default!r} even if callback fails, got {result!r}"

        @settings(max_examples=100)
        @given(
            exc_type=exc_type_strategy,
            msg=error_message_strategy,
        )
        def test_callback_called_before_return(
            self, exc_type: Type[Exception], msg: str
        ):
            """
            Property 10: 回调函数调用
            
            For any safe_call with on_error callback, the callback should
            be called before the function returns.
            
            Validates: Requirements 1.6
            """
            assume(msg.strip())
            
            execution_order = []
            
            def callback(exc):
                execution_order.append('callback')
            
            @safe_call(catch=(exc_type,), on_error=callback)
            def test_function():
                raise exc_type(msg)
            
            test_function()
            execution_order.append('returned')
            
            # 验证回调在返回之前被调用
            assert execution_order == ['callback', 'returned'], \
                f"Callback should be called before return, got {execution_order}"
