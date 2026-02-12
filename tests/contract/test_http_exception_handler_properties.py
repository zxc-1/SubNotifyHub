"""Property tests for HTTP exception handler.

**Feature: exception-handling-improvement**
**Property 9: HTTP 异常重试行为**

**Validates: Requirements 8.2, 8.3, 8.4**

For any HTTP timeout or connection error, the system should retry.
For any HTTP 4xx error, the system should NOT retry.
For any HTTP 5xx error, the system should retry.
"""
from __future__ import annotations

from typing import List, Type
from unittest.mock import MagicMock

import httpx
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


from core.http import (
    is_retryable_http_exception,
    is_client_error,
    is_server_error,
    is_timeout_error,
    is_connection_error,
    HttpRetryStrategy,
    with_http_retry,
    RETRYABLE_HTTP_EXCEPTIONS,
    NON_RETRYABLE_HTTP_EXCEPTIONS,
)
from core.exceptions import NetworkError, ExternalServiceError


# === Helper Functions ===

def create_http_status_error(status_code: int) -> httpx.HTTPStatusError:
    """创建 HTTPStatusError 异常。"""
    request = httpx.Request("GET", "http://test.com")
    response = httpx.Response(status_code, request=request)
    return httpx.HTTPStatusError(
        f"HTTP {status_code} error",
        request=request,
        response=response,
    )


# === Unit Tests ===

class TestIsRetryableHttpException:
    """Unit tests for is_retryable_http_exception function."""

    def test_timeout_exception_is_retryable(self):
        """TimeoutException should be retryable."""
        exc = httpx.TimeoutException("timeout")
        assert is_retryable_http_exception(exc) is True

    def test_connect_error_is_retryable(self):
        """ConnectError should be retryable."""
        exc = httpx.ConnectError("connection failed")
        assert is_retryable_http_exception(exc) is True

    def test_read_timeout_is_retryable(self):
        """ReadTimeout should be retryable."""
        exc = httpx.ReadTimeout("read timeout")
        assert is_retryable_http_exception(exc) is True

    def test_network_error_is_retryable(self):
        """NetworkError should be retryable."""
        exc = httpx.NetworkError("network error")
        assert is_retryable_http_exception(exc) is True

    def test_4xx_error_not_retryable(self):
        """4xx HTTP errors should not be retryable."""
        for status_code in [400, 401, 403, 404, 422, 429]:
            exc = create_http_status_error(status_code)
            assert is_retryable_http_exception(exc) is False, \
                f"HTTP {status_code} should not be retryable"

    def test_5xx_error_is_retryable(self):
        """5xx HTTP errors should be retryable."""
        for status_code in [500, 502, 503, 504]:
            exc = create_http_status_error(status_code)
            assert is_retryable_http_exception(exc) is True, \
                f"HTTP {status_code} should be retryable"

    def test_invalid_url_not_retryable(self):
        """InvalidURL should not be retryable."""
        exc = httpx.InvalidURL("invalid url")
        assert is_retryable_http_exception(exc) is False


class TestIsClientError:
    """Unit tests for is_client_error function."""

    def test_4xx_is_client_error(self):
        """4xx status codes should be client errors."""
        for status_code in [400, 401, 403, 404, 422, 429, 499]:
            exc = create_http_status_error(status_code)
            assert is_client_error(exc) is True, \
                f"HTTP {status_code} should be client error"

    def test_5xx_is_not_client_error(self):
        """5xx status codes should not be client errors."""
        for status_code in [500, 502, 503, 504]:
            exc = create_http_status_error(status_code)
            assert is_client_error(exc) is False, \
                f"HTTP {status_code} should not be client error"

    def test_timeout_is_not_client_error(self):
        """TimeoutException should not be client error."""
        exc = httpx.TimeoutException("timeout")
        assert is_client_error(exc) is False


class TestIsServerError:
    """Unit tests for is_server_error function."""

    def test_5xx_is_server_error(self):
        """5xx status codes should be server errors."""
        for status_code in [500, 502, 503, 504, 599]:
            exc = create_http_status_error(status_code)
            assert is_server_error(exc) is True, \
                f"HTTP {status_code} should be server error"

    def test_4xx_is_not_server_error(self):
        """4xx status codes should not be server errors."""
        for status_code in [400, 401, 403, 404]:
            exc = create_http_status_error(status_code)
            assert is_server_error(exc) is False, \
                f"HTTP {status_code} should not be server error"


class TestIsTimeoutError:
    """Unit tests for is_timeout_error function."""

    def test_httpx_timeout_is_timeout(self):
        """httpx.TimeoutException should be timeout error."""
        exc = httpx.TimeoutException("timeout")
        assert is_timeout_error(exc) is True

    def test_builtin_timeout_is_timeout(self):
        """Built-in TimeoutError should be timeout error."""
        exc = TimeoutError("timeout")
        assert is_timeout_error(exc) is True

    def test_connect_error_is_not_timeout(self):
        """ConnectError should not be timeout error."""
        exc = httpx.ConnectError("connection failed")
        assert is_timeout_error(exc) is False


class TestIsConnectionError:
    """Unit tests for is_connection_error function."""

    def test_httpx_connect_error_is_connection_error(self):
        """httpx.ConnectError should be connection error."""
        exc = httpx.ConnectError("connection failed")
        assert is_connection_error(exc) is True

    def test_httpx_network_error_is_connection_error(self):
        """httpx.NetworkError should be connection error."""
        exc = httpx.NetworkError("network error")
        assert is_connection_error(exc) is True

    def test_builtin_connection_error_is_connection_error(self):
        """Built-in ConnectionError should be connection error."""
        exc = ConnectionError("connection refused")
        assert is_connection_error(exc) is True

    def test_timeout_is_not_connection_error(self):
        """TimeoutException should not be connection error."""
        exc = httpx.TimeoutException("timeout")
        assert is_connection_error(exc) is False


class TestHttpRetryStrategy:
    """Unit tests for HttpRetryStrategy."""

    def test_default_values(self):
        """HttpRetryStrategy should have sensible defaults."""
        strategy = HttpRetryStrategy()
        assert strategy.max_retries == 3
        assert strategy.backoff_base == 1.0
        assert strategy.backoff_max == 30.0

    def test_should_retry_timeout(self):
        """should_retry should return True for timeout errors."""
        strategy = HttpRetryStrategy()
        exc = httpx.TimeoutException("timeout")
        assert strategy.should_retry(exc, 0) is True

    def test_should_retry_5xx(self):
        """should_retry should return True for 5xx errors."""
        strategy = HttpRetryStrategy()
        exc = create_http_status_error(500)
        assert strategy.should_retry(exc, 0) is True

    def test_should_not_retry_4xx(self):
        """should_retry should return False for 4xx errors."""
        strategy = HttpRetryStrategy()
        exc = create_http_status_error(404)
        assert strategy.should_retry(exc, 0) is False

    def test_should_not_retry_at_max_attempts(self):
        """should_retry should return False when max attempts reached."""
        strategy = HttpRetryStrategy(max_retries=3)
        exc = httpx.TimeoutException("timeout")
        assert strategy.should_retry(exc, 3) is False


class TestWithHttpRetry:
    """Unit tests for with_http_retry decorator."""

    def test_successful_call_no_retry(self):
        """Successful call should not trigger retry."""
        call_count = 0
        
        @with_http_retry()
        def successful_func():
            nonlocal call_count
            call_count += 1
            return "success"
        
        result = successful_func()
        assert result == "success"
        assert call_count == 1

    def test_4xx_error_no_retry(self):
        """4xx error should not trigger retry."""
        call_count = 0
        
        @with_http_retry()
        def client_error_func():
            nonlocal call_count
            call_count += 1
            raise create_http_status_error(404)
        
        with pytest.raises(ExternalServiceError) as exc_info:
            client_error_func()
        
        assert call_count == 1  # 只调用一次，不重试
        assert "404" in str(exc_info.value)

    def test_timeout_error_retries(self):
        """Timeout error should trigger retry."""
        call_count = 0
        
        @with_http_retry(strategy=HttpRetryStrategy(max_retries=2, backoff_base=0.01))
        def timeout_func():
            nonlocal call_count
            call_count += 1
            raise httpx.TimeoutException("timeout")
        
        with pytest.raises(NetworkError):
            timeout_func()
        
        # 应该重试：初始调用 + 2 次重试 = 3 次
        assert call_count == 3

    def test_5xx_error_retries(self):
        """5xx error should trigger retry."""
        call_count = 0
        
        @with_http_retry(strategy=HttpRetryStrategy(max_retries=2, backoff_base=0.01))
        def server_error_func():
            nonlocal call_count
            call_count += 1
            raise create_http_status_error(500)
        
        with pytest.raises(ExternalServiceError):
            server_error_func()
        
        # 应该重试：初始调用 + 2 次重试 = 3 次
        assert call_count == 3

    def test_retry_then_success(self):
        """Should succeed after retry."""
        call_count = 0
        
        @with_http_retry(strategy=HttpRetryStrategy(max_retries=3, backoff_base=0.01))
        def retry_then_success_func():
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                raise httpx.TimeoutException("timeout")
            return "success"
        
        result = retry_then_success_func()
        assert result == "success"
        assert call_count == 2  # 第一次失败，第二次成功

    def test_on_retry_callback_called(self):
        """on_retry callback should be called on each retry."""
        retry_calls: List[tuple] = []
        
        def on_retry(exc, attempt):
            retry_calls.append((type(exc).__name__, attempt))
        
        @with_http_retry(
            strategy=HttpRetryStrategy(max_retries=2, backoff_base=0.01),
            on_retry=on_retry,
        )
        def retry_func():
            raise httpx.TimeoutException("timeout")
        
        with pytest.raises(NetworkError):
            retry_func()
        
        # 应该有 2 次重试回调（attempt 0 和 1）
        assert len(retry_calls) == 2
        assert retry_calls[0] == ("TimeoutException", 0)
        assert retry_calls[1] == ("TimeoutException", 1)


# === Property-Based Tests ===

if HAS_HYPOTHESIS:

    class TestHttpExceptionRetryPropertyBased:
        """Property-based tests for HTTP exception retry behavior.
        
        Feature: exception-handling-improvement, Property 9: HTTP 异常重试行为
        Validates: Requirements 8.2, 8.3, 8.4
        """

        @settings(max_examples=100)
        @given(
            status_code=st.integers(min_value=400, max_value=499),
            max_retries=st.integers(min_value=1, max_value=5),
        )
        def test_4xx_error_never_retries(self, status_code: int, max_retries: int):
            """
            Property 9: HTTP 异常重试行为
            
            For any HTTP 4xx error, the system should NOT retry,
            regardless of max_retries setting.
            
            Validates: Requirements 8.3
            """
            call_count = 0
            
            @with_http_retry(
                strategy=HttpRetryStrategy(max_retries=max_retries, backoff_base=0.001)
            )
            def client_error_func():
                nonlocal call_count
                call_count += 1
                raise create_http_status_error(status_code)
            
            with pytest.raises(ExternalServiceError):
                client_error_func()
            
            # 4xx 错误不应该重试，只调用一次
            assert call_count == 1, \
                f"HTTP {status_code} should not retry, but was called {call_count} times"

        @settings(max_examples=100)
        @given(
            status_code=st.integers(min_value=500, max_value=599),
            max_retries=st.integers(min_value=1, max_value=5),
        )
        def test_5xx_error_retries_up_to_max(self, status_code: int, max_retries: int):
            """
            Property 9: HTTP 异常重试行为
            
            For any HTTP 5xx error, the system should retry
            up to max_retries times.
            
            Validates: Requirements 8.4
            """
            call_count = 0
            
            @with_http_retry(
                strategy=HttpRetryStrategy(max_retries=max_retries, backoff_base=0.001)
            )
            def server_error_func():
                nonlocal call_count
                call_count += 1
                raise create_http_status_error(status_code)
            
            with pytest.raises(ExternalServiceError):
                server_error_func()
            
            # 应该重试：初始调用 + max_retries 次重试
            expected_calls = max_retries + 1
            assert call_count == expected_calls, \
                f"HTTP {status_code} should retry {max_retries} times, expected {expected_calls} calls, got {call_count}"

        @settings(max_examples=100)
        @given(
            max_retries=st.integers(min_value=1, max_value=5),
        )
        def test_timeout_error_retries_up_to_max(self, max_retries: int):
            """
            Property 9: HTTP 异常重试行为
            
            For any HTTP timeout error, the system should retry
            up to max_retries times.
            
            Validates: Requirements 8.2
            """
            call_count = 0
            
            @with_http_retry(
                strategy=HttpRetryStrategy(max_retries=max_retries, backoff_base=0.001)
            )
            def timeout_func():
                nonlocal call_count
                call_count += 1
                raise httpx.TimeoutException("timeout")
            
            with pytest.raises(NetworkError):
                timeout_func()
            
            # 应该重试：初始调用 + max_retries 次重试
            expected_calls = max_retries + 1
            assert call_count == expected_calls, \
                f"Timeout should retry {max_retries} times, expected {expected_calls} calls, got {call_count}"

        @settings(max_examples=100)
        @given(
            max_retries=st.integers(min_value=1, max_value=5),
        )
        def test_connection_error_retries_up_to_max(self, max_retries: int):
            """
            Property 9: HTTP 异常重试行为
            
            For any HTTP connection error, the system should retry
            up to max_retries times.
            
            Validates: Requirements 8.2
            """
            call_count = 0
            
            @with_http_retry(
                strategy=HttpRetryStrategy(max_retries=max_retries, backoff_base=0.001)
            )
            def connection_error_func():
                nonlocal call_count
                call_count += 1
                raise httpx.ConnectError("connection failed")
            
            with pytest.raises(NetworkError):
                connection_error_func()
            
            # 应该重试：初始调用 + max_retries 次重试
            expected_calls = max_retries + 1
            assert call_count == expected_calls, \
                f"ConnectError should retry {max_retries} times, expected {expected_calls} calls, got {call_count}"

        @settings(max_examples=100)
        @given(
            success_on_attempt=st.integers(min_value=1, max_value=4),
        )
        def test_retry_succeeds_eventually(self, success_on_attempt: int):
            """
            Property 9: HTTP 异常重试行为
            
            For any retryable error that succeeds on a later attempt,
            the retry mechanism should return the successful result.
            
            Validates: Requirements 8.2, 8.4
            """
            call_count = 0
            max_retries = success_on_attempt + 1  # 确保有足够的重试次数
            
            @with_http_retry(
                strategy=HttpRetryStrategy(max_retries=max_retries, backoff_base=0.001)
            )
            def eventually_succeeds():
                nonlocal call_count
                call_count += 1
                if call_count < success_on_attempt:
                    raise httpx.TimeoutException("timeout")
                return "success"
            
            result = eventually_succeeds()
            
            assert result == "success", "Should return success after retries"
            assert call_count == success_on_attempt, \
                f"Should succeed on attempt {success_on_attempt}, got {call_count}"

        @settings(max_examples=100)
        @given(
            status_code=st.integers(min_value=400, max_value=499),
        )
        def test_is_client_error_consistent(self, status_code: int):
            """
            Property 9: HTTP 异常重试行为
            
            For any 4xx status code, is_client_error() should return True
            and is_retryable_http_exception() should return False.
            
            Validates: Requirements 8.3
            """
            exc = create_http_status_error(status_code)
            
            assert is_client_error(exc) is True, \
                f"HTTP {status_code} should be client error"
            assert is_retryable_http_exception(exc) is False, \
                f"HTTP {status_code} should not be retryable"

        @settings(max_examples=100)
        @given(
            status_code=st.integers(min_value=500, max_value=599),
        )
        def test_is_server_error_consistent(self, status_code: int):
            """
            Property 9: HTTP 异常重试行为
            
            For any 5xx status code, is_server_error() should return True
            and is_retryable_http_exception() should return True.
            
            Validates: Requirements 8.4
            """
            exc = create_http_status_error(status_code)
            
            assert is_server_error(exc) is True, \
                f"HTTP {status_code} should be server error"
            assert is_retryable_http_exception(exc) is True, \
                f"HTTP {status_code} should be retryable"

        @settings(max_examples=100)
        @given(
            exc_type=st.sampled_from([
                httpx.TimeoutException,
                httpx.ConnectError,
                httpx.ReadTimeout,
                httpx.NetworkError,
            ]),
        )
        def test_network_exceptions_are_retryable(self, exc_type: Type[Exception]):
            """
            Property 9: HTTP 异常重试行为
            
            For any network-related exception type (timeout, connect error, etc.),
            is_retryable_http_exception() should return True.
            
            Validates: Requirements 8.2
            """
            exc = exc_type("test error")
            
            assert is_retryable_http_exception(exc) is True, \
                f"{exc_type.__name__} should be retryable"

        @settings(max_examples=100)
        @given(
            max_retries=st.integers(min_value=1, max_value=5),
        )
        def test_is_retryable_consistent_with_retry_behavior(self, max_retries: int):
            """
            Property 9: HTTP 异常重试行为
            
            For any exception, is_retryable_http_exception() should correctly
            predict whether the exception will be retried.
            
            Validates: Requirements 8.2, 8.3, 8.4
            """
            # 测试可重试异常
            retryable_exc = httpx.TimeoutException("timeout")
            assert is_retryable_http_exception(retryable_exc) is True
            
            strategy = HttpRetryStrategy(max_retries=max_retries)
            assert strategy.should_retry(retryable_exc, 0) is True
            
            # 测试不可重试异常（4xx）
            non_retryable_exc = create_http_status_error(404)
            assert is_retryable_http_exception(non_retryable_exc) is False
            assert strategy.should_retry(non_retryable_exc, 0) is False
            
            # 测试可重试异常（5xx）
            server_error_exc = create_http_status_error(500)
            assert is_retryable_http_exception(server_error_exc) is True
            assert strategy.should_retry(server_error_exc, 0) is True
