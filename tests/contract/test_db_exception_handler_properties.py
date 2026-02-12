"""Property tests for database exception handler.

**Feature: exception-handling-improvement**
**Property 8: 数据库异常重试行为**

**Validates: Requirements 7.1, 7.3**

For any database connection error, the system should retry.
For any database integrity error, the system should NOT retry.
"""
from __future__ import annotations

import sqlite3
from typing import List, Type
from unittest.mock import MagicMock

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
        @staticmethod
        def booleans():
            return None


from core.exceptions import (
    is_retryable_db_exception,
    is_integrity_error,
    DatabaseRetryStrategy,
    with_db_retry,
    RETRYABLE_DB_EXCEPTIONS,
    NON_RETRYABLE_DB_EXCEPTIONS,
)
from core.exceptions import DatabaseError


# === Test Fixtures ===

# 可重试的数据库异常（连接相关）
RETRYABLE_EXCEPTIONS_WITH_MSG = [
    (sqlite3.OperationalError, "database is locked"),
    (sqlite3.OperationalError, "unable to open database file"),
    (sqlite3.OperationalError, "disk i/o error"),
    (sqlite3.InterfaceError, "connection closed"),
    (ConnectionError, "connection refused"),
    (TimeoutError, "operation timed out"),
]

# 不可重试的数据库异常（完整性错误）
NON_RETRYABLE_EXCEPTIONS_WITH_MSG = [
    (sqlite3.IntegrityError, "UNIQUE constraint failed"),
    (sqlite3.IntegrityError, "FOREIGN KEY constraint failed"),
    (sqlite3.IntegrityError, "NOT NULL constraint failed"),
    (sqlite3.ProgrammingError, "no such table"),
    (sqlite3.DataError, "data too long"),
]


# === Unit Tests ===

class TestIsRetryableDbException:
    """Unit tests for is_retryable_db_exception function."""

    def test_integrity_error_not_retryable(self):
        """IntegrityError should not be retryable."""
        exc = sqlite3.IntegrityError("UNIQUE constraint failed")
        assert is_retryable_db_exception(exc) is False

    def test_programming_error_not_retryable(self):
        """ProgrammingError should not be retryable."""
        exc = sqlite3.ProgrammingError("no such table")
        assert is_retryable_db_exception(exc) is False

    def test_data_error_not_retryable(self):
        """DataError should not be retryable."""
        exc = sqlite3.DataError("data error")
        assert is_retryable_db_exception(exc) is False

    def test_operational_error_locked_is_retryable(self):
        """OperationalError with 'database is locked' should be retryable."""
        exc = sqlite3.OperationalError("database is locked")
        assert is_retryable_db_exception(exc) is True

    def test_operational_error_connection_is_retryable(self):
        """OperationalError with 'connection' should be retryable."""
        exc = sqlite3.OperationalError("connection failed")
        assert is_retryable_db_exception(exc) is True

    def test_operational_error_no_such_table_not_retryable(self):
        """OperationalError with 'no such table' should not be retryable."""
        exc = sqlite3.OperationalError("no such table: users")
        assert is_retryable_db_exception(exc) is False

    def test_interface_error_is_retryable(self):
        """InterfaceError should be retryable."""
        exc = sqlite3.InterfaceError("interface error")
        assert is_retryable_db_exception(exc) is True

    def test_connection_error_is_retryable(self):
        """ConnectionError should be retryable."""
        exc = ConnectionError("connection refused")
        assert is_retryable_db_exception(exc) is True

    def test_timeout_error_is_retryable(self):
        """TimeoutError should be retryable."""
        exc = TimeoutError("operation timed out")
        assert is_retryable_db_exception(exc) is True


class TestIsIntegrityError:
    """Unit tests for is_integrity_error function."""

    def test_integrity_error_returns_true(self):
        """IntegrityError should return True."""
        exc = sqlite3.IntegrityError("constraint failed")
        assert is_integrity_error(exc) is True

    def test_operational_error_returns_false(self):
        """OperationalError should return False."""
        exc = sqlite3.OperationalError("database is locked")
        assert is_integrity_error(exc) is False

    def test_value_error_returns_false(self):
        """ValueError should return False."""
        exc = ValueError("invalid value")
        assert is_integrity_error(exc) is False


class TestDatabaseRetryStrategy:
    """Unit tests for DatabaseRetryStrategy."""

    def test_default_values(self):
        """DatabaseRetryStrategy should have sensible defaults."""
        strategy = DatabaseRetryStrategy()
        assert strategy.max_retries == 3
        assert strategy.backoff_base == 0.5
        assert strategy.backoff_max == 10.0

    def test_should_retry_connection_error(self):
        """should_retry should return True for connection errors."""
        strategy = DatabaseRetryStrategy()
        exc = sqlite3.OperationalError("database is locked")
        assert strategy.should_retry(exc, 0) is True

    def test_should_not_retry_integrity_error(self):
        """should_retry should return False for integrity errors."""
        strategy = DatabaseRetryStrategy()
        exc = sqlite3.IntegrityError("UNIQUE constraint failed")
        assert strategy.should_retry(exc, 0) is False

    def test_should_not_retry_at_max_attempts(self):
        """should_retry should return False when max attempts reached."""
        strategy = DatabaseRetryStrategy(max_retries=3)
        exc = sqlite3.OperationalError("database is locked")
        assert strategy.should_retry(exc, 3) is False


class TestWithDbRetry:
    """Unit tests for with_db_retry decorator."""

    def test_successful_call_no_retry(self):
        """Successful call should not trigger retry."""
        call_count = 0
        
        @with_db_retry()
        def successful_func():
            nonlocal call_count
            call_count += 1
            return "success"
        
        result = successful_func()
        assert result == "success"
        assert call_count == 1

    def test_integrity_error_no_retry(self):
        """IntegrityError should not trigger retry."""
        call_count = 0
        
        @with_db_retry()
        def integrity_error_func():
            nonlocal call_count
            call_count += 1
            raise sqlite3.IntegrityError("UNIQUE constraint failed")
        
        with pytest.raises(DatabaseError) as exc_info:
            integrity_error_func()
        
        assert call_count == 1  # 只调用一次，不重试
        assert "UNIQUE constraint failed" in str(exc_info.value)

    def test_connection_error_retries(self):
        """Connection error should trigger retry."""
        call_count = 0
        
        @with_db_retry(strategy=DatabaseRetryStrategy(max_retries=2, backoff_base=0.01))
        def connection_error_func():
            nonlocal call_count
            call_count += 1
            raise sqlite3.OperationalError("database is locked")
        
        with pytest.raises(DatabaseError):
            connection_error_func()
        
        # 应该重试：初始调用 + 2 次重试 = 3 次
        assert call_count == 3

    def test_retry_then_success(self):
        """Should succeed after retry."""
        call_count = 0
        
        @with_db_retry(strategy=DatabaseRetryStrategy(max_retries=3, backoff_base=0.01))
        def retry_then_success_func():
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                raise sqlite3.OperationalError("database is locked")
            return "success"
        
        result = retry_then_success_func()
        assert result == "success"
        assert call_count == 2  # 第一次失败，第二次成功

    def test_on_retry_callback_called(self):
        """on_retry callback should be called on each retry."""
        retry_calls: List[tuple] = []
        
        def on_retry(exc, attempt):
            retry_calls.append((type(exc).__name__, attempt))
        
        @with_db_retry(
            strategy=DatabaseRetryStrategy(max_retries=2, backoff_base=0.01),
            on_retry=on_retry,
        )
        def retry_func():
            raise sqlite3.OperationalError("database is locked")
        
        with pytest.raises(DatabaseError):
            retry_func()
        
        # 应该有 2 次重试回调（attempt 0 和 1）
        assert len(retry_calls) == 2
        assert retry_calls[0] == ("OperationalError", 0)
        assert retry_calls[1] == ("OperationalError", 1)

    def test_on_failure_callback_called(self):
        """on_failure callback should be called when all retries exhausted."""
        failure_calls: List[str] = []
        
        def on_failure(exc):
            failure_calls.append(type(exc).__name__)
        
        @with_db_retry(
            strategy=DatabaseRetryStrategy(max_retries=1, backoff_base=0.01),
            on_failure=on_failure,
        )
        def failure_func():
            raise sqlite3.OperationalError("database is locked")
        
        with pytest.raises(DatabaseError):
            failure_func()
        
        assert len(failure_calls) == 1
        assert failure_calls[0] == "OperationalError"


# === Property-Based Tests ===

if HAS_HYPOTHESIS:

    class TestDbExceptionRetryPropertyBased:
        """Property-based tests for database exception retry behavior.
        
        Feature: exception-handling-improvement, Property 8: 数据库异常重试行为
        Validates: Requirements 7.1, 7.3
        """

        @settings(max_examples=100)
        @given(
            max_retries=st.integers(min_value=1, max_value=5),
        )
        def test_integrity_error_never_retries(self, max_retries: int):
            """
            Property 8: 数据库异常重试行为
            
            For any database integrity error, the system should NOT retry,
            regardless of max_retries setting.
            
            Validates: Requirements 7.3
            """
            call_count = 0
            
            @with_db_retry(
                strategy=DatabaseRetryStrategy(max_retries=max_retries, backoff_base=0.001)
            )
            def integrity_error_func():
                nonlocal call_count
                call_count += 1
                raise sqlite3.IntegrityError("UNIQUE constraint failed")
            
            with pytest.raises(DatabaseError):
                integrity_error_func()
            
            # 完整性错误不应该重试，只调用一次
            assert call_count == 1, \
                f"IntegrityError should not retry, but was called {call_count} times"

        @settings(max_examples=100)
        @given(
            max_retries=st.integers(min_value=1, max_value=5),
        )
        def test_connection_error_retries_up_to_max(self, max_retries: int):
            """
            Property 8: 数据库异常重试行为
            
            For any database connection error, the system should retry
            up to max_retries times.
            
            Validates: Requirements 7.1
            """
            call_count = 0
            
            @with_db_retry(
                strategy=DatabaseRetryStrategy(max_retries=max_retries, backoff_base=0.001)
            )
            def connection_error_func():
                nonlocal call_count
                call_count += 1
                raise sqlite3.OperationalError("database is locked")
            
            with pytest.raises(DatabaseError):
                connection_error_func()
            
            # 应该重试：初始调用 + max_retries 次重试
            expected_calls = max_retries + 1
            assert call_count == expected_calls, \
                f"Expected {expected_calls} calls, got {call_count}"

        @settings(max_examples=100)
        @given(
            success_on_attempt=st.integers(min_value=1, max_value=4),
        )
        def test_retry_succeeds_eventually(self, success_on_attempt: int):
            """
            Property 8: 数据库异常重试行为
            
            For any connection error that succeeds on a later attempt,
            the retry mechanism should return the successful result.
            
            Validates: Requirements 7.1
            """
            call_count = 0
            max_retries = success_on_attempt + 1  # 确保有足够的重试次数
            
            @with_db_retry(
                strategy=DatabaseRetryStrategy(max_retries=max_retries, backoff_base=0.001)
            )
            def eventually_succeeds():
                nonlocal call_count
                call_count += 1
                if call_count < success_on_attempt:
                    raise sqlite3.OperationalError("database is locked")
                return "success"
            
            result = eventually_succeeds()
            
            assert result == "success", "Should return success after retries"
            assert call_count == success_on_attempt, \
                f"Should succeed on attempt {success_on_attempt}, got {call_count}"

        @settings(max_examples=100)
        @given(
            exc_type=st.sampled_from([
                sqlite3.IntegrityError,
                sqlite3.ProgrammingError,
                sqlite3.DataError,
            ]),
        )
        def test_non_retryable_exceptions_not_retried(self, exc_type: Type[Exception]):
            """
            Property 8: 数据库异常重试行为
            
            For any non-retryable database exception type (IntegrityError,
            ProgrammingError, DataError), the system should NOT retry.
            
            Validates: Requirements 7.3
            """
            call_count = 0
            
            @with_db_retry(
                strategy=DatabaseRetryStrategy(max_retries=3, backoff_base=0.001)
            )
            def non_retryable_func():
                nonlocal call_count
                call_count += 1
                raise exc_type("test error")
            
            with pytest.raises((DatabaseError, exc_type)):
                non_retryable_func()
            
            # 非可重试异常不应该重试
            assert call_count == 1, \
                f"{exc_type.__name__} should not retry, but was called {call_count} times"

        @settings(max_examples=100)
        @given(
            max_retries=st.integers(min_value=1, max_value=5),
        )
        def test_is_retryable_consistent_with_retry_behavior(self, max_retries: int):
            """
            Property 8: 数据库异常重试行为
            
            For any exception, is_retryable_db_exception() should correctly
            predict whether the exception will be retried.
            
            Validates: Requirements 7.1, 7.3
            """
            # 测试可重试异常
            retryable_exc = sqlite3.OperationalError("database is locked")
            assert is_retryable_db_exception(retryable_exc) is True
            
            strategy = DatabaseRetryStrategy(max_retries=max_retries)
            assert strategy.should_retry(retryable_exc, 0) is True
            
            # 测试不可重试异常
            non_retryable_exc = sqlite3.IntegrityError("constraint failed")
            assert is_retryable_db_exception(non_retryable_exc) is False
            assert strategy.should_retry(non_retryable_exc, 0) is False

        @settings(max_examples=100)
        @given(
            max_retries=st.integers(min_value=1, max_value=5),
        )
        def test_timeout_error_retries(self, max_retries: int):
            """
            Property 8: 数据库异常重试行为
            
            For any timeout error, the system should retry.
            
            Validates: Requirements 7.1
            """
            call_count = 0
            
            @with_db_retry(
                strategy=DatabaseRetryStrategy(max_retries=max_retries, backoff_base=0.001)
            )
            def timeout_func():
                nonlocal call_count
                call_count += 1
                raise TimeoutError("operation timed out")
            
            with pytest.raises(DatabaseError):
                timeout_func()
            
            # 超时错误应该重试
            expected_calls = max_retries + 1
            assert call_count == expected_calls, \
                f"TimeoutError should retry, expected {expected_calls} calls, got {call_count}"

        @settings(max_examples=100)
        @given(
            max_retries=st.integers(min_value=1, max_value=5),
        )
        def test_interface_error_retries(self, max_retries: int):
            """
            Property 8: 数据库异常重试行为
            
            For any interface error, the system should retry.
            
            Validates: Requirements 7.1
            """
            call_count = 0
            
            @with_db_retry(
                strategy=DatabaseRetryStrategy(max_retries=max_retries, backoff_base=0.001)
            )
            def interface_error_func():
                nonlocal call_count
                call_count += 1
                raise sqlite3.InterfaceError("interface error")
            
            with pytest.raises(DatabaseError):
                interface_error_func()
            
            # 接口错误应该重试
            expected_calls = max_retries + 1
            assert call_count == expected_calls, \
                f"InterfaceError should retry, expected {expected_calls} calls, got {call_count}"
