"""恢复策略模块。

提供重试策略、熔断器和重试装饰器，用于处理可恢复的异常。
支持指数退避、最大重试次数、熔断器状态管理等功能。

人话版业务日志要求：
- 重试/熔断相关事件必须可见（默认日志级别即可看见）
- 回调/关闭等防御性 except 不允许静默吞没（建议 warn_once 防刷屏）

Requirements: 5.1, 5.2, 5.3
"""

from __future__ import annotations

import asyncio
import inspect
import time
from dataclasses import dataclass, field
from enum import Enum
from functools import wraps
from threading import Lock
from typing import Any, Callable, Optional, Tuple, Type, TypeVar

from core.exceptions.base import DegradedContext, ExternalServiceError
from core.logging import get_biz_logger, get_biz_logger_adapter

T = TypeVar("T")
F = TypeVar("F", bound=Callable[..., Any])

_logger = get_biz_logger(__name__)
_biz = get_biz_logger_adapter(__name__)


class CircuitState(Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half-open"


@dataclass
class RetryStrategy:
    """重试策略配置。"""

    max_retries: int = 3
    backoff_base: float = 1.0
    backoff_max: float = 30.0
    retryable_exceptions: Tuple[Type[Exception], ...] = (Exception,)

    def get_delay(self, attempt: int) -> float:
        delay = self.backoff_base * (2**attempt)
        return min(delay, self.backoff_max)

    def should_retry(self, exc: Exception, attempt: int) -> bool:
        if attempt >= self.max_retries:
            return False
        return isinstance(exc, self.retryable_exceptions)


@dataclass
class CircuitBreaker:
    """熔断器实现。"""

    failure_threshold: int = 5
    recovery_timeout: float = 30.0
    name: str = "default"

    _failures: int = field(default=0, init=False, repr=False)
    _last_failure_time: Optional[float] = field(default=None, init=False, repr=False)
    _state: CircuitState = field(default=CircuitState.CLOSED, init=False, repr=False)
    _lock: Lock = field(default_factory=Lock, init=False, repr=False)

    @property
    def state(self) -> CircuitState:
        with self._lock:
            return self._state

    @property
    def failures(self) -> int:
        with self._lock:
            return self._failures

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            self._last_failure_time = time.time()
            if self._failures >= self.failure_threshold:
                if self._state != CircuitState.OPEN:
                    _logger.warn(
                        f"熔断器已触发：{self.name} 连续失败达到 {self._failures}/{self.failure_threshold}，已进入 OPEN 状态。"
                        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                        "建议：检查下游服务/网络，并考虑降级或扩容。",
                        circuit_name=self.name,
                        failures=self._failures,
                        threshold=self.failure_threshold,
                        state=self._state.value,
                    )
                self._state = CircuitState.OPEN

    def record_success(self) -> None:
        with self._lock:
            old_state = self._state
            self._failures = 0
            self._state = CircuitState.CLOSED
            if old_state == CircuitState.HALF_OPEN:
                _logger.ok(
                    f"熔断器已恢复：{self.name} 半开测试请求成功，已恢复正常状态。无需操作。",
                    circuit_name=self.name,
                    old_state=old_state.value,
                    new_state=self._state.value,
                )

    def can_execute(self) -> bool:
        with self._lock:
            if self._state == CircuitState.CLOSED:
                return True

            if self._state == CircuitState.OPEN:
                if self._last_failure_time is not None:
                    elapsed = time.time() - self._last_failure_time
                    if elapsed >= self.recovery_timeout:
                        self._state = CircuitState.HALF_OPEN
                        _logger.info(
                            f"熔断器进入半开：{self.name} 已等待 {elapsed:.1f}s，允许少量测试请求通过。请观察后续成功率，避免短时间内放量。",
                            circuit_name=self.name,
                            waited_seconds=round(elapsed, 1),
                            recovery_timeout=self.recovery_timeout,
                            new_state=self._state.value,
                        )
                        return True
                return False

            # HALF_OPEN
            return True

    def reset(self) -> None:
        with self._lock:
            self._failures = 0
            self._last_failure_time = None
            self._state = CircuitState.CLOSED


class CircuitBreakerOpenError(Exception):
    """熔断器打开时抛出的异常。"""

    def __init__(self, circuit_name: str):
        super().__init__(f"Circuit breaker '{circuit_name}' is open")
        self.circuit_name = circuit_name


def build_degraded_context(
    *,
    source: str,
    reason: str,
    recovered_by: str,
    impact_scope: str,
    detail: str = "",
) -> DegradedContext:
    return DegradedContext(
        source=source,
        reason=reason,
        recovered_by=recovered_by,
        impact_scope=impact_scope,
        detail=detail,
    )


@dataclass(frozen=True)
class _RetryRuntime:
    strategy: RetryStrategy
    circuit_breaker: Optional[CircuitBreaker]
    on_retry: Optional[Callable[[Exception, int], None]]
    on_failure: Optional[Callable[[Exception], None]]
    func_name: str


async def _maybe_async_sleep(delay: float, *, is_async: bool) -> None:
    if is_async:
        await asyncio.sleep(delay)
    else:
        time.sleep(delay)


def _warn_callback_once(label: str, *, func_name: str, callback_exc: Exception) -> None:
    _biz.warn_once(
        f"重试回调执行失败：{label} 在 {func_name} 抛出 {type(callback_exc).__name__}（{callback_exc}）。"
        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。建议：检查回调实现，避免在回调里再次抛异常。",
        key=f"retry_cb|{label}|{func_name}|{type(callback_exc).__name__}",
        function=func_name,
        callback=label,
        callback_exc_type=type(callback_exc).__name__,
        exc_info=True,
    )


def _check_circuit(runtime: _RetryRuntime) -> None:
    circuit_breaker = runtime.circuit_breaker
    if circuit_breaker is None or circuit_breaker.can_execute():
        return
    _biz.warn_once(
        f"熔断器已打开：{circuit_breaker.name} 当前处于 OPEN 状态，已拒绝执行 {runtime.func_name}。"
        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。建议：等待恢复窗口或先做降级处理。",
        key=f"circuit_open|{circuit_breaker.name}|{runtime.func_name}",
        circuit_name=circuit_breaker.name,
        function=runtime.func_name,
    )
    raise CircuitBreakerOpenError(circuit_breaker.name)


def _record_retry_failure(runtime: _RetryRuntime, exc: Exception) -> None:
    if runtime.circuit_breaker is not None:
        runtime.circuit_breaker.record_failure()


def _record_retry_success(runtime: _RetryRuntime) -> None:
    if runtime.circuit_breaker is not None:
        runtime.circuit_breaker.record_success()


def _log_retry_attempt(runtime: _RetryRuntime, *, exc: Exception, attempt: int, total_attempts: int, delay: float) -> None:
    _logger.warn(
        f"操作将重试：{runtime.func_name} 第 {attempt}/{total_attempts} 次失败（{type(exc).__name__}），{delay:.2f}s 后重试。"
        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。建议：检查下游服务/网络，必要时调大超时或降级。",
        function=runtime.func_name,
        attempt=attempt,
        total=total_attempts,
        delay=delay,
        exc_type=type(exc).__name__,
    )


def _run_retry_callback(runtime: _RetryRuntime, exc: Exception, attempt0: int) -> None:
    if runtime.on_retry is None:
        return
    try:
        runtime.on_retry(exc, attempt0)
    except Exception as cb_exc:
        _warn_callback_once("on_retry", func_name=runtime.func_name, callback_exc=cb_exc)


def _run_failure_callback(runtime: _RetryRuntime, exc: Exception) -> None:
    if runtime.on_failure is None:
        return
    try:
        runtime.on_failure(exc)
    except Exception as cb_exc:
        _warn_callback_once("on_failure", func_name=runtime.func_name, callback_exc=cb_exc)


def _raise_retry_exhausted(runtime: _RetryRuntime, last_exception: Optional[Exception]) -> None:
    if last_exception is None:
        raise ExternalServiceError("Unexpected state in retry logic")
    _run_failure_callback(runtime, last_exception)
    _logger.fail(
        f"操作重试耗尽：{runtime.func_name} 连续失败 {runtime.strategy.max_retries + 1} 次，已放弃。"
        "建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。建议：检查下游服务/网络，并考虑降级或报警。",
        function=runtime.func_name,
        max_retries=runtime.strategy.max_retries,
        last_exc_type=type(last_exception).__name__,
        exc=last_exception,
    )
    raise last_exception


async def _run_async_retry_loop(func: Callable[..., Any], runtime: _RetryRuntime, *args: Any, **kwargs: Any) -> Any:
    _check_circuit(runtime)
    last_exception: Optional[Exception] = None
    total_attempts = runtime.strategy.max_retries + 1
    for attempt0 in range(total_attempts):
        try:
            result = await func(*args, **kwargs)
            _record_retry_success(runtime)
            return result
        except runtime.strategy.retryable_exceptions as exc:
            last_exception = exc
            if not await _handle_retry_exception(runtime, exc=exc, attempt0=attempt0, total_attempts=total_attempts, is_async=True):
                break
    _raise_retry_exhausted(runtime, last_exception)


def _run_sync_retry_loop(func: Callable[..., Any], runtime: _RetryRuntime, *args: Any, **kwargs: Any) -> Any:
    _check_circuit(runtime)
    last_exception: Optional[Exception] = None
    total_attempts = runtime.strategy.max_retries + 1
    for attempt0 in range(total_attempts):
        try:
            result = func(*args, **kwargs)
            _record_retry_success(runtime)
            return result
        except runtime.strategy.retryable_exceptions as exc:
            last_exception = exc
            if not _handle_sync_retry_exception(runtime, exc=exc, attempt0=attempt0, total_attempts=total_attempts):
                break
    _raise_retry_exhausted(runtime, last_exception)


async def _handle_retry_exception(runtime: _RetryRuntime, *, exc: Exception, attempt0: int, total_attempts: int, is_async: bool) -> bool:
    _record_retry_failure(runtime, exc)
    if not runtime.strategy.should_retry(exc, attempt0):
        return False
    delay = runtime.strategy.get_delay(attempt0)
    _log_retry_attempt(runtime, exc=exc, attempt=attempt0 + 1, total_attempts=total_attempts, delay=delay)
    _run_retry_callback(runtime, exc, attempt0)
    await _maybe_async_sleep(delay, is_async=is_async)
    return True


def _handle_sync_retry_exception(runtime: _RetryRuntime, *, exc: Exception, attempt0: int, total_attempts: int) -> bool:
    _record_retry_failure(runtime, exc)
    if not runtime.strategy.should_retry(exc, attempt0):
        return False
    delay = runtime.strategy.get_delay(attempt0)
    _log_retry_attempt(runtime, exc=exc, attempt=attempt0 + 1, total_attempts=total_attempts, delay=delay)
    _run_retry_callback(runtime, exc, attempt0)
    time.sleep(delay)
    return True


def with_retry(
    *,
    strategy: Optional[RetryStrategy] = None,
    circuit_breaker: Optional[CircuitBreaker] = None,
    on_retry: Optional[Callable[[Exception, int], None]] = None,
    on_failure: Optional[Callable[[Exception], None]] = None,
) -> Callable[[F], F]:
    """重试装饰器。"""
    retry_strategy = strategy or RetryStrategy()

    def decorator(func: F) -> F:
        runtime = _RetryRuntime(retry_strategy, circuit_breaker, on_retry, on_failure, getattr(func, "__name__", "<unknown>"))
        if inspect.iscoroutinefunction(func):

            @wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                return await _run_async_retry_loop(func, runtime, *args, **kwargs)

            return async_wrapper  # type: ignore[return-value]

        @wraps(func)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            return _run_sync_retry_loop(func, runtime, *args, **kwargs)

        return sync_wrapper  # type: ignore[return-value]

    return decorator
