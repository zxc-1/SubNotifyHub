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
    """构造共享 degraded 上下文。"""

    return DegradedContext(
        source=source,
        reason=reason,
        recovered_by=recovered_by,
        impact_scope=impact_scope,
        detail=detail,
    )


def with_retry(
    *,
    strategy: Optional[RetryStrategy] = None,
    circuit_breaker: Optional[CircuitBreaker] = None,
    on_retry: Optional[Callable[[Exception, int], None]] = None,
    on_failure: Optional[Callable[[Exception], None]] = None,
) -> Callable[[F], F]:
    """重试装饰器。"""

    if strategy is None:
        strategy = RetryStrategy()

    def _warn_callback_once(label: str, *, func_name: str, callback_exc: Exception) -> None:
        _biz.warn_once(
            f"重试回调执行失败：{label} 在 {func_name} 抛出 {type(callback_exc).__name__}（{callback_exc}）。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议：检查回调实现，避免在回调里再次抛异常。",
            key=f"retry_cb|{label}|{func_name}|{type(callback_exc).__name__}",
            function=func_name,
            callback=label,
            callback_exc_type=type(callback_exc).__name__,
            exc_info=True,
        )

    def decorator(func: F) -> F:
        func_name = getattr(func, "__name__", "<unknown>")

        def _check_circuit() -> None:
            if circuit_breaker is not None and not circuit_breaker.can_execute():
                _biz.warn_once(
                    f"熔断器已打开：{circuit_breaker.name} 当前处于 OPEN 状态，已拒绝执行 {func_name}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                    "建议：等待恢复窗口或先做降级处理。",
                    key=f"circuit_open|{circuit_breaker.name}|{func_name}",
                    circuit_name=circuit_breaker.name,
                    function=func_name,
                )
                raise CircuitBreakerOpenError(circuit_breaker.name)

        if inspect.iscoroutinefunction(func):

            @wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                _check_circuit()

                last_exception: Optional[Exception] = None
                total_attempts = strategy.max_retries + 1

                for attempt0 in range(total_attempts):
                    attempt = attempt0 + 1
                    try:
                        result = await func(*args, **kwargs)
                        if circuit_breaker is not None:
                            circuit_breaker.record_success()
                        return result
                    except strategy.retryable_exceptions as e:
                        last_exception = e
                        if circuit_breaker is not None:
                            circuit_breaker.record_failure()

                        if not strategy.should_retry(e, attempt0):
                            break

                        delay = strategy.get_delay(attempt0)
                        _logger.warn(
                            f"操作将重试：{func_name} 第 {attempt}/{total_attempts} 次失败（{type(e).__name__}），{delay:.2f}s 后重试。"
                            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                            "建议：检查下游服务/网络，必要时调大超时或降级。",
                            function=func_name,
                            attempt=attempt,
                            total=total_attempts,
                            delay=delay,
                            exc_type=type(e).__name__,
                        )

                        if on_retry is not None:
                            try:
                                on_retry(e, attempt0)
                            except Exception as cb_exc:
                                _warn_callback_once("on_retry", func_name=func_name, callback_exc=cb_exc)

                        await asyncio.sleep(delay)

                if last_exception is not None:
                    if on_failure is not None:
                        try:
                            on_failure(last_exception)
                        except Exception as cb_exc:
                            _warn_callback_once("on_failure", func_name=func_name, callback_exc=cb_exc)

                    _logger.fail(
                        f"操作重试耗尽：{func_name} 连续失败 {total_attempts} 次，已放弃。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                        "建议：检查下游服务/网络，并考虑降级或报警。",
                        function=func_name,
                        max_retries=strategy.max_retries,
                        last_exc_type=type(last_exception).__name__,
                        exc=last_exception,
                    )
                    raise last_exception

                raise ExternalServiceError("Unexpected state in retry logic")

            return async_wrapper  # type: ignore[return-value]

        @wraps(func)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            _check_circuit()

            last_exception: Optional[Exception] = None
            total_attempts = strategy.max_retries + 1

            for attempt0 in range(total_attempts):
                attempt = attempt0 + 1
                try:
                    result = func(*args, **kwargs)
                    if circuit_breaker is not None:
                        circuit_breaker.record_success()
                    return result
                except strategy.retryable_exceptions as e:
                    last_exception = e
                    if circuit_breaker is not None:
                        circuit_breaker.record_failure()

                    if not strategy.should_retry(e, attempt0):
                        break

                    delay = strategy.get_delay(attempt0)
                    _logger.warn(
                        f"操作将重试：{func_name} 第 {attempt}/{total_attempts} 次失败（{type(e).__name__}），{delay:.2f}s 后重试。"
                        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                        "建议：检查下游服务/网络，必要时调大超时或降级。",
                        function=func_name,
                        attempt=attempt,
                        total=total_attempts,
                        delay=delay,
                        exc_type=type(e).__name__,
                    )

                    if on_retry is not None:
                        try:
                            on_retry(e, attempt0)
                        except Exception as cb_exc:
                            _warn_callback_once("on_retry", func_name=func_name, callback_exc=cb_exc)

                    time.sleep(delay)

            if last_exception is not None:
                if on_failure is not None:
                    try:
                        on_failure(last_exception)
                    except Exception as cb_exc:
                        _warn_callback_once("on_failure", func_name=func_name, callback_exc=cb_exc)

                _logger.fail(
                    f"操作重试耗尽：{func_name} 连续失败 {total_attempts} 次，已放弃。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                    "建议：检查下游服务/网络，并考虑降级或报警。",
                    function=func_name,
                    max_retries=strategy.max_retries,
                    last_exc_type=type(last_exception).__name__,
                    exc=last_exception,
                )
                raise last_exception

            raise ExternalServiceError("Unexpected state in retry logic")

        return sync_wrapper  # type: ignore[return-value]

    return decorator
