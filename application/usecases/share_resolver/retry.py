from __future__ import annotations

import asyncio
import functools
import time
from typing import Any, Callable, Dict, List, Optional, Tuple, Type, TypeVar

from core.exceptions.base import ExternalServiceError
from core.logging import get_biz_logger
from core.suppress import suppress

"""Retry and error handling utilities for TMDB API calls."""


biz = get_biz_logger(__name__)


class TMDBAPIError(Exception):
    """Base class for TMDB API errors."""

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        error_type: str = "unknown",
        context: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_type = error_type
        self.context = context or {}

    def to_dict(self) -> Dict[str, Any]:
        return {"error_type": self.error_type, "message": self.message, "status_code": self.status_code, **self.context}


class TMDBTimeoutError(TMDBAPIError):
    """TMDB API timeout error."""

    def __init__(
        self,
        message: str = "TMDB API request timed out",
        *,
        timeout_seconds: Optional[float] = None,
        context: Optional[Dict[str, Any]] = None,
    ):
        ctx = context or {}
        if timeout_seconds is not None:
            ctx["timeout_seconds"] = timeout_seconds
        super().__init__(message, error_type="timeout", context=ctx)
        self.timeout_seconds = timeout_seconds


class TMDBRateLimitError(TMDBAPIError):
    """TMDB API rate limit error (HTTP 429)."""

    def __init__(
        self,
        message: str = "TMDB API rate limit exceeded",
        *,
        retry_after: Optional[int] = None,
        context: Optional[Dict[str, Any]] = None,
    ):
        ctx = context or {}
        if retry_after is not None:
            ctx["retry_after"] = retry_after
        super().__init__(message, status_code=429, error_type="rate_limit", context=ctx)
        self.retry_after = retry_after


class TMDBUnavailableError(TMDBAPIError):
    """TMDB API unavailable error (HTTP 5xx)."""

    def __init__(
        self,
        message: str = "TMDB API temporarily unavailable",
        *,
        status_code: Optional[int] = None,
        context: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message, status_code=status_code or 503, error_type="unavailable", context=context)


class TMDBNotFoundError(TMDBAPIError):
    """TMDB resource not found error (HTTP 404)."""

    def __init__(
        self,
        message: str = "TMDB resource not found",
        *,
        resource_type: Optional[str] = None,
        resource_id: Optional[int] = None,
        context: Optional[Dict[str, Any]] = None,
    ):
        ctx = context or {}
        if resource_type:
            ctx["resource_type"] = resource_type
        if resource_id:
            ctx["resource_id"] = resource_id
        super().__init__(message, status_code=404, error_type="not_found", context=ctx)


RETRYABLE_EXCEPTIONS: Tuple[Type[Exception], ...] = (
    TMDBTimeoutError,
    TMDBRateLimitError,
    TMDBUnavailableError,
    asyncio.TimeoutError,
    ConnectionError,
    OSError,
)

NON_RETRYABLE_EXCEPTIONS: Tuple[Type[Exception], ...] = (
    TMDBNotFoundError,
    ValueError,
    TypeError,
)

T = TypeVar("T")


def compute_backoff_delay(attempt: int, base_delay: float = 1.0, max_delay: float = 30.0, jitter: float = 0.1) -> float:
    """Compute exponential backoff delay with jitter."""
    import random

    delay = base_delay * (2**attempt)
    delay = min(delay, max_delay)
    if jitter > 0:
        delay = delay + delay * jitter * random.random()
    return delay


def _retryable_exception_types(retryable_exceptions: Optional[Tuple[Type[Exception], ...]]) -> Tuple[Type[Exception], ...]:
    return retryable_exceptions if retryable_exceptions is not None else RETRYABLE_EXCEPTIONS


def _retry_delay_for_error(error: Exception, attempt: int, base_delay: float, max_delay: float) -> float:
    delay = compute_backoff_delay(attempt, base_delay, max_delay)
    if isinstance(error, TMDBRateLimitError) and error.retry_after:
        return max(delay, float(error.retry_after))
    return delay


def _log_retry_attempt(error: Exception, attempt: int, max_retries: int, delay: float) -> None:
    biz.warn(
        "⚠️ TMDB API 调用失败，将在稍后重试：详情见字段。",
        stage="tmdb_retry",
        attempt=attempt + 1,
        max_retries=max_retries,
        delay_sec=round(delay, 3),
        err=type(error).__name__,
        reason=str(error)[:200],
    )


def _notify_retry_callback(on_retry: Optional[Callable[[Exception, int], None]], error: Exception, attempt: int) -> None:
    if not on_retry:
        return
    try:
        on_retry(error, attempt)
    except Exception as e2:
        suppress(site="share_resolver/retry:on_retry", exc=e2, fallback=None)


async def _call_with_retry(
    func: Callable[..., Any],
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    *,
    max_retries: int,
    base_delay: float,
    max_delay: float,
    retryable_exceptions: Tuple[Type[Exception], ...],
    on_retry: Optional[Callable[[Exception, int], None]],
) -> Any:
    last_exception = None
    for attempt in range(max_retries + 1):
        try:
            return await func(*args, **kwargs)
        except retryable_exceptions as e:
            last_exception = e
            if attempt >= max_retries:
                break
            delay = _retry_delay_for_error(e, attempt, base_delay, max_delay)
            _log_retry_attempt(e, attempt, max_retries, delay)
            _notify_retry_callback(on_retry, e, attempt)
            await asyncio.sleep(delay)
        except NON_RETRYABLE_EXCEPTIONS:
            raise
    if last_exception:
        raise last_exception
    raise ExternalServiceError("Retry logic error")


def with_retry(
    max_retries: int = 2,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    retryable_exceptions: Optional[Tuple[Type[Exception], ...]] = None,
    on_retry: Optional[Callable[[Exception, int], None]] = None,
):
    """Decorator for async functions with exponential backoff retry."""
    retryable_exceptions = _retryable_exception_types(retryable_exceptions)

    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            return await _call_with_retry(
                func,
                args,
                kwargs,
                max_retries=max_retries,
                base_delay=base_delay,
                max_delay=max_delay,
                retryable_exceptions=retryable_exceptions,
                on_retry=on_retry,
            )

        return wrapper

    return decorator


def log_api_error(
    error: Exception,
    *,
    operation: str,
    share_code_hash: Optional[str] = None,
    hint_count: Optional[int] = None,
    tmdb_id: Optional[int] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Log API error with structured context."""
    error_dict: Dict[str, Any] = {
        "operation": operation,
        "error_class": type(error).__name__,
        "error_message": str(error),
    }
    if share_code_hash:
        error_dict["share_code_hash"] = share_code_hash
    if hint_count is not None:
        error_dict["hint_count"] = hint_count
    if tmdb_id is not None:
        error_dict["tmdb_id"] = tmdb_id
    if isinstance(error, TMDBAPIError):
        error_dict.update(error.to_dict())
    if extra:
        error_dict.update(extra)
    if isinstance(error, (TMDBTimeoutError, TMDBUnavailableError)):
        biz.warn("⚠️ TMDB API 暂时不可用：请求失败将按重试策略处理。无需操作。", stage="tmdb_api", **error_dict)
    elif isinstance(error, TMDBRateLimitError):
        biz.warn("⚠️ TMDB API 触发限流：将按 retry-after/backoff 重试。建议稍后再试以避免持续限流。", stage="tmdb_api", **error_dict)
    elif isinstance(error, TMDBNotFoundError):
        biz.detail("TMDB 未找到资源", stage="tmdb_api", **error_dict)
    else:
        biz.fail("❌ TMDB API 未知错误：发生非预期异常，可能无法继续解析。建议检查网络/代理/API Key，并查看错误详情。", stage="tmdb_api", **error_dict)
    return error_dict


def classify_http_error(status_code: int, response_text: Optional[str] = None, context: Optional[Dict[str, Any]] = None) -> TMDBAPIError:
    """Classify HTTP error into appropriate TMDB error type."""
    ctx = context or {}
    if status_code == 404:
        return TMDBNotFoundError(message=response_text or "Resource not found", context=ctx)
    elif status_code == 429:
        retry_after = _parse_retry_after(ctx.get("retry_after"))
        return TMDBRateLimitError(
            message=response_text or "Rate limit exceeded",
            retry_after=retry_after,
            context=ctx,
        )
    elif 500 <= status_code < 600:
        return TMDBUnavailableError(message=response_text or f"Server error {status_code}", status_code=status_code, context=ctx)
    else:
        return TMDBAPIError(
            message=response_text or f"HTTP error {status_code}",
            status_code=status_code,
            error_type="http_error",
            context=ctx,
        )


def is_retryable_error(error: Exception) -> bool:
    """Check if an error is retryable."""
    return isinstance(error, RETRYABLE_EXCEPTIONS)


def is_temporary_unavailable(error: Exception) -> bool:
    """Check if error indicates temporary unavailability."""
    if isinstance(error, (TMDBTimeoutError, TMDBUnavailableError, TMDBRateLimitError)):
        return True
    if isinstance(error, asyncio.TimeoutError):
        return True
    if isinstance(error, (ConnectionError, OSError)):
        return True
    return False


def _parse_retry_after(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        retry_after = int(value)
    except (TypeError, ValueError):
        return None
    return retry_after if retry_after >= 0 else None


class RetryContext:
    """Context manager for tracking retry state."""

    def __init__(self, max_retries: int = 2, base_delay: float = 1.0):
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.attempt = 0
        self.errors: List[Exception] = []
        self.start_time: Optional[float] = None
        self.end_time: Optional[float] = None

    def __enter__(self) -> "RetryContext":
        # Use a monotonic clock for durations to avoid issues when system time jumps.
        self.start_time = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        self.end_time = time.perf_counter()
        return False

    @property
    def elapsed_time(self) -> float:
        if self.start_time is None:
            return 0.0
        return (self.end_time or time.perf_counter()) - self.start_time

    @property
    def can_retry(self) -> bool:
        return self.attempt < self.max_retries

    def record_error(self, error: Exception) -> None:
        self.errors.append(error)
        self.attempt += 1

    def get_delay(self) -> float:
        return compute_backoff_delay(self.attempt, base_delay=self.base_delay)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "attempts": self.attempt + 1,
            "max_retries": self.max_retries,
            "elapsed_time": round(self.elapsed_time, 3),
            "error_count": len(self.errors),
            "last_error": str(self.errors[-1]) if self.errors else None,
        }
