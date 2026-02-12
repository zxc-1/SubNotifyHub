"""Property-based tests for retry module.

Tests:
- Exponential backoff delay computation
- Error classification
- Retry decorator behavior
"""

from __future__ import annotations

import asyncio
import pytest
from hypothesis import given, strategies as st, settings, assume

from application.usecases.share_resolver.retry import (
    TMDBAPIError,
    TMDBTimeoutError,
    TMDBRateLimitError,
    TMDBUnavailableError,
    TMDBNotFoundError,
    compute_backoff_delay,
    classify_http_error,
    is_retryable_error,
    is_temporary_unavailable,
    with_retry,
    RetryContext,
)


# =============================================================================
# Strategies
# =============================================================================

attempt_strategy = st.integers(min_value=0, max_value=10)
delay_strategy = st.floats(min_value=0.1, max_value=10.0, allow_nan=False)
max_delay_strategy = st.floats(min_value=1.0, max_value=100.0, allow_nan=False)
jitter_strategy = st.floats(min_value=0.0, max_value=0.5, allow_nan=False)
status_code_strategy = st.integers(min_value=100, max_value=599)


# =============================================================================
# Backoff Delay Properties
# =============================================================================

class TestBackoffDelay:
    """Tests for exponential backoff delay computation."""
    
    @settings(max_examples=100)
    @given(
        attempt=attempt_strategy,
        base_delay=delay_strategy,
        max_delay=max_delay_strategy,
    )
    def test_delay_bounded_by_max(self, attempt: int, base_delay: float, max_delay: float):
        """
        **Feature: tmdb-recognition-optimization, Property: Backoff Bounded**
        **Validates: Requirements 10.1**
        
        Backoff delay SHALL NOT exceed max_delay.
        """
        assume(max_delay >= base_delay)
        
        delay = compute_backoff_delay(
            attempt,
            base_delay=base_delay,
            max_delay=max_delay,
            jitter=0.0,  # No jitter for deterministic test
        )
        
        assert delay <= max_delay
    
    @settings(max_examples=100)
    @given(
        attempt=attempt_strategy,
        base_delay=delay_strategy,
    )
    def test_delay_non_negative(self, attempt: int, base_delay: float):
        """Backoff delay SHALL always be non-negative."""
        delay = compute_backoff_delay(
            attempt,
            base_delay=base_delay,
            jitter=0.0,
        )
        
        assert delay >= 0
    
    @settings(max_examples=100)
    @given(
        base_delay=delay_strategy,
        max_delay=max_delay_strategy,
    )
    def test_delay_increases_with_attempt(self, base_delay: float, max_delay: float):
        """
        **Feature: tmdb-recognition-optimization, Property: Exponential Growth**
        **Validates: Requirements 10.1**
        
        Backoff delay SHALL increase (or stay same at cap) with each attempt.
        """
        assume(max_delay >= base_delay * 4)  # Ensure room for growth
        
        delays = [
            compute_backoff_delay(i, base_delay=base_delay, max_delay=max_delay, jitter=0.0)
            for i in range(5)
        ]
        
        # Each delay should be >= previous (monotonic non-decreasing)
        for i in range(1, len(delays)):
            assert delays[i] >= delays[i - 1]
    
    @settings(max_examples=100)
    @given(
        attempt=attempt_strategy,
        base_delay=delay_strategy,
        jitter=jitter_strategy,
    )
    def test_jitter_adds_randomness(self, attempt: int, base_delay: float, jitter: float):
        """Jitter SHALL add at most jitter * delay to the base delay."""
        assume(jitter > 0)
        
        base = compute_backoff_delay(attempt, base_delay=base_delay, jitter=0.0)
        with_jitter = compute_backoff_delay(attempt, base_delay=base_delay, jitter=jitter)
        
        # With jitter, delay should be >= base and <= base * (1 + jitter)
        assert with_jitter >= base
        assert with_jitter <= base * (1 + jitter + 0.01)  # Small epsilon for float precision


# =============================================================================
# Error Classification Properties
# =============================================================================

class TestErrorClassification:
    """Tests for HTTP error classification."""
    
    @settings(max_examples=100)
    @given(
        status_code=st.integers(min_value=500, max_value=599),
    )
    def test_5xx_classified_as_unavailable(self, status_code: int):
        """
        **Feature: tmdb-recognition-optimization, Property: 5xx Classification**
        **Validates: Requirements 10.1**
        
        HTTP 5xx errors SHALL be classified as TMDBUnavailableError.
        """
        error = classify_http_error(status_code)
        
        assert isinstance(error, TMDBUnavailableError)
        assert error.status_code == status_code
        assert error.error_type == "unavailable"
    
    def test_429_classified_as_rate_limit(self):
        """HTTP 429 SHALL be classified as TMDBRateLimitError."""
        error = classify_http_error(429)
        
        assert isinstance(error, TMDBRateLimitError)
        assert error.status_code == 429
        assert error.error_type == "rate_limit"
    
    def test_404_classified_as_not_found(self):
        """HTTP 404 SHALL be classified as TMDBNotFoundError."""
        error = classify_http_error(404)
        
        assert isinstance(error, TMDBNotFoundError)
        assert error.status_code == 404
        assert error.error_type == "not_found"
    
    @settings(max_examples=100)
    @given(
        status_code=st.integers(min_value=400, max_value=499).filter(lambda x: x not in (404, 429)),
    )
    def test_4xx_classified_as_generic(self, status_code: int):
        """Other 4xx errors SHALL be classified as generic TMDBAPIError."""
        error = classify_http_error(status_code)
        
        assert isinstance(error, TMDBAPIError)
        assert not isinstance(error, (TMDBNotFoundError, TMDBRateLimitError))
        assert error.status_code == status_code


# =============================================================================
# Retryable Error Properties
# =============================================================================

class TestRetryableErrors:
    """Tests for retryable error detection."""
    
    def test_timeout_is_retryable(self):
        """TMDBTimeoutError SHALL be retryable."""
        error = TMDBTimeoutError()
        assert is_retryable_error(error)
    
    def test_rate_limit_is_retryable(self):
        """TMDBRateLimitError SHALL be retryable."""
        error = TMDBRateLimitError()
        assert is_retryable_error(error)
    
    def test_unavailable_is_retryable(self):
        """TMDBUnavailableError SHALL be retryable."""
        error = TMDBUnavailableError()
        assert is_retryable_error(error)
    
    def test_not_found_is_not_retryable(self):
        """TMDBNotFoundError SHALL NOT be retryable."""
        error = TMDBNotFoundError()
        assert not is_retryable_error(error)
    
    def test_asyncio_timeout_is_retryable(self):
        """asyncio.TimeoutError SHALL be retryable."""
        error = asyncio.TimeoutError()
        assert is_retryable_error(error)
    
    def test_connection_error_is_retryable(self):
        """ConnectionError SHALL be retryable."""
        error = ConnectionError()
        assert is_retryable_error(error)


# =============================================================================
# Temporary Unavailable Properties
# =============================================================================

class TestTemporaryUnavailable:
    """Tests for temporary unavailability detection."""
    
    def test_timeout_is_temporary(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Timeout Temporary**
        **Validates: Requirements 10.2**
        
        TMDBTimeoutError SHALL indicate temporary unavailability.
        """
        error = TMDBTimeoutError()
        assert is_temporary_unavailable(error)
    
    def test_unavailable_is_temporary(self):
        """TMDBUnavailableError SHALL indicate temporary unavailability."""
        error = TMDBUnavailableError()
        assert is_temporary_unavailable(error)
    
    def test_rate_limit_is_temporary(self):
        """TMDBRateLimitError SHALL indicate temporary unavailability."""
        error = TMDBRateLimitError()
        assert is_temporary_unavailable(error)
    
    def test_not_found_is_not_temporary(self):
        """TMDBNotFoundError SHALL NOT indicate temporary unavailability."""
        error = TMDBNotFoundError()
        assert not is_temporary_unavailable(error)
    
    def test_generic_error_is_not_temporary(self):
        """Generic TMDBAPIError SHALL NOT indicate temporary unavailability."""
        error = TMDBAPIError("test error")
        assert not is_temporary_unavailable(error)


# =============================================================================
# Error Serialization Properties
# =============================================================================

class TestErrorSerialization:
    """Tests for error serialization."""
    
    @settings(max_examples=100)
    @given(
        message=st.text(min_size=1, max_size=100),
        status_code=status_code_strategy,
    )
    def test_error_to_dict_contains_required_fields(self, message: str, status_code: int):
        """Error to_dict SHALL contain error_type and message."""
        error = TMDBAPIError(message, status_code=status_code)
        d = error.to_dict()
        
        assert "error_type" in d
        assert "message" in d
        assert d["message"] == message
    
    def test_timeout_error_contains_timeout_seconds(self):
        """TMDBTimeoutError to_dict SHALL contain timeout_seconds if provided."""
        error = TMDBTimeoutError(timeout_seconds=30.0)
        d = error.to_dict()
        
        assert d.get("timeout_seconds") == 30.0
    
    def test_rate_limit_error_contains_retry_after(self):
        """TMDBRateLimitError to_dict SHALL contain retry_after if provided."""
        error = TMDBRateLimitError(retry_after=60)
        d = error.to_dict()
        
        assert d.get("retry_after") == 60


# =============================================================================
# Retry Context Properties
# =============================================================================

class TestRetryContext:
    """Tests for RetryContext."""
    
    @settings(max_examples=100)
    @given(
        max_retries=st.integers(min_value=0, max_value=10),
    )
    def test_can_retry_respects_max(self, max_retries: int):
        """can_retry SHALL return False after max_retries attempts."""
        ctx = RetryContext(max_retries=max_retries)
        
        # Initially can retry
        if max_retries > 0:
            assert ctx.can_retry
        
        # After max_retries errors, cannot retry
        for _ in range(max_retries):
            ctx.record_error(Exception("test"))
        
        assert not ctx.can_retry
    
    @settings(max_examples=100)
    @given(
        error_count=st.integers(min_value=1, max_value=10),
    )
    def test_errors_recorded(self, error_count: int):
        """record_error SHALL track all errors."""
        ctx = RetryContext(max_retries=error_count + 1)
        
        for i in range(error_count):
            ctx.record_error(Exception(f"error {i}"))
        
        assert len(ctx.errors) == error_count
        assert ctx.attempt == error_count
    
    def test_to_dict_contains_required_fields(self):
        """to_dict SHALL contain attempts, max_retries, and error_count."""
        ctx = RetryContext(max_retries=3)
        ctx.record_error(Exception("test"))
        
        d = ctx.to_dict()
        
        assert "attempts" in d
        assert "max_retries" in d
        assert "error_count" in d
        assert d["error_count"] == 1


# =============================================================================
# Retry Decorator Integration Tests
# =============================================================================

class TestRetryDecorator:
    """Integration tests for retry decorator."""
    
    def test_retry_on_timeout(self):
        """
        **Feature: tmdb-recognition-optimization, Property: Retry on Timeout**
        **Validates: Requirements 10.1**
        
        with_retry SHALL retry on TMDBTimeoutError.
        """
        call_count = 0
        
        @with_retry(max_retries=2, base_delay=0.01)
        async def flaky_function():
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise TMDBTimeoutError()
            return "success"
        
        result = asyncio.run(flaky_function())
        
        assert result == "success"
        assert call_count == 3  # 1 initial + 2 retries
    
    def test_no_retry_on_not_found(self):
        """with_retry SHALL NOT retry on TMDBNotFoundError."""
        call_count = 0
        
        @with_retry(max_retries=2, base_delay=0.01)
        async def not_found_function():
            nonlocal call_count
            call_count += 1
            raise TMDBNotFoundError()
        
        with pytest.raises(TMDBNotFoundError):
            asyncio.run(not_found_function())
        
        assert call_count == 1  # No retries
    
    def test_exhausted_retries_raises(self):
        """with_retry SHALL raise after exhausting retries."""
        call_count = 0
        
        @with_retry(max_retries=2, base_delay=0.01)
        async def always_fails():
            nonlocal call_count
            call_count += 1
            raise TMDBUnavailableError()
        
        with pytest.raises(TMDBUnavailableError):
            asyncio.run(always_fails())
        
        assert call_count == 3  # 1 initial + 2 retries
    
    def test_success_on_first_try(self):
        """with_retry SHALL return immediately on success."""
        call_count = 0
        
        @with_retry(max_retries=2, base_delay=0.01)
        async def success_function():
            nonlocal call_count
            call_count += 1
            return "success"
        
        result = asyncio.run(success_function())
        
        assert result == "success"
        assert call_count == 1
