"""HTTP 异常处理模块。

提供专门的 HTTP 异常处理逻辑，包括：
- 超时/连接错误重试（指数退避）
- 4xx 错误不重试
- 5xx 错误重试
- 确保连接正确关闭

Requirements: 8.1, 8.2, 8.3, 8.4, 8.5
"""

from __future__ import annotations

import inspect
from contextlib import asynccontextmanager, contextmanager
from functools import wraps
from typing import Any, Callable, Generator, Optional, Tuple, Type, TypeVar

import httpx

from core.exceptions.base import ExternalServiceError, NetworkError
from core.exceptions.recovery import RetryStrategy
from core.exceptions.runtime_template import (
    SafeContextHandler,
    async_safe_context_template,
    attach_runtime_policy_details,
    build_runtime_policy_details,
    execute_retry_async,
    execute_retry_sync,
    is_runtime_template_handled_exception,
    safe_context_template,
)
from core.logging import get_biz_logger, get_biz_logger_adapter

T = TypeVar("T")
F = TypeVar("F", bound=Callable[..., Any])

_logger = get_biz_logger(__name__)
_biz = get_biz_logger_adapter(__name__)


def _http_runtime_policy_details(
    *,
    error_code: str,
    error_class: str = "真故障异常",
    handling_semantics: str = "fail-fast",
    failure_stage: str,
    trace_id: Optional[str] = None,
) -> dict[str, str]:
    return build_runtime_policy_details(
        error_code=error_code,
        error_category="http_api",
        error_class=error_class,
        handling_semantics=handling_semantics,
        failure_stage=failure_stage,
        trace_id=trace_id,
    )


def _http_runtime_policy_details_for_exception(
    exc: Exception,
    *,
    error_code: str,
    failure_stage: str,
) -> dict[str, str]:
    cached = getattr(exc, "_runtime_policy_details", None)
    if isinstance(cached, dict):
        return {key: str(value) for key, value in cached.items()}
    details = _http_runtime_policy_details(error_code=error_code, failure_stage=failure_stage)
    try:
        exc._runtime_policy_details = details
    except Exception as marker_exc:
        _biz.detail(
            "ℹ️ HTTP 异常 runtime policy 缓存失败：将继续使用当前字段。",
            error=type(marker_exc).__name__,
        )
    return details


# 可重试的 HTTP 异常类型（网络/连接错误）
RETRYABLE_HTTP_EXCEPTIONS: Tuple[Type[Exception], ...] = (
    httpx.TimeoutException,  # 所有超时异常
    httpx.ConnectError,  # 连接错误
    httpx.ReadTimeout,  # 读取超时
    httpx.WriteTimeout,  # 写入超时
    httpx.ConnectTimeout,  # 连接超时
    httpx.PoolTimeout,  # 连接池超时
    httpx.NetworkError,  # 网络错误
    ConnectionError,  # 通用连接错误
    TimeoutError,  # 通用超时错误
)

# 不可重试的 HTTP 异常类型（客户端错误）
NON_RETRYABLE_HTTP_EXCEPTIONS: Tuple[Type[Exception], ...] = (
    httpx.InvalidURL,  # 无效 URL
    httpx.UnsupportedProtocol,  # 不支持的协议
)


def is_retryable_http_exception(exc: Exception) -> bool:
    """判断 HTTP 异常是否可重试。

    超时、连接错误、5xx 服务器错误可重试。
    4xx 客户端错误不可重试。

    Requirements: 8.2, 8.3, 8.4
    """
    if isinstance(exc, NON_RETRYABLE_HTTP_EXCEPTIONS):
        return False

    if isinstance(exc, httpx.HTTPStatusError):
        status_code = exc.response.status_code
        if 400 <= status_code < 500:
            return False
        if 500 <= status_code < 600:
            return True
        return False

    return isinstance(exc, RETRYABLE_HTTP_EXCEPTIONS)


def is_client_error(exc: Exception) -> bool:
    """判断是否为 HTTP 4xx 客户端错误。"""
    return isinstance(exc, httpx.HTTPStatusError) and 400 <= exc.response.status_code < 500


def is_server_error(exc: Exception) -> bool:
    """判断是否为 HTTP 5xx 服务器错误。"""
    return isinstance(exc, httpx.HTTPStatusError) and 500 <= exc.response.status_code < 600


def is_timeout_error(exc: Exception) -> bool:
    """判断是否为超时错误。"""
    return isinstance(exc, (httpx.TimeoutException, TimeoutError))


def is_connection_error(exc: Exception) -> bool:
    """判断是否为连接错误。"""
    return isinstance(exc, (httpx.ConnectError, httpx.NetworkError, ConnectionError))


class HttpRetryStrategy(RetryStrategy):
    """HTTP 专用重试策略。"""

    def __init__(self, max_retries: int = 3, backoff_base: float = 1.0, backoff_max: float = 30.0) -> None:
        super().__init__(
            max_retries=max_retries,
            backoff_base=backoff_base,
            backoff_max=backoff_max,
            retryable_exceptions=RETRYABLE_HTTP_EXCEPTIONS,
        )

    def should_retry(self, exc: Exception, attempt: int) -> bool:
        if attempt >= self.max_retries:
            return False
        return is_retryable_http_exception(exc)


def with_http_retry(
    *,
    strategy: Optional[HttpRetryStrategy] = None,
    on_retry: Optional[Callable[[Exception, int], None]] = None,
    on_failure: Optional[Callable[[Exception], None]] = None,
) -> Callable[[F], F]:
    """HTTP 操作重试装饰器。

    日志要求（人话版业务日志）：
    - 每次重试：⚠️ ...：...。建议/后续步骤
    - 最终失败：❌ ...：...。建议/后续步骤
    """

    if strategy is None:
        strategy = HttpRetryStrategy()

    def _log_retry(kind: str, *, func_name: str, attempt: int, total: int, delay: float, exc: Exception, status_code: Any = None) -> None:
        exc_type = type(exc).__name__
        if kind == "timeout":
            msg = (
                f"HTTP 请求将重试：{func_name} 第 {attempt}/{total} 次失败（{exc_type} 超时），{delay:.2f}s 后重试。"
                "建议：检查网络/代理/目标服务延迟，必要时调大超时。"
            )
        elif kind == "connect":
            msg = f"HTTP 请求将重试：{func_name} 第 {attempt}/{total} 次失败（{exc_type} 连接错误），{delay:.2f}s 后重试。建议：检查 DNS/代理/目标服务可达性。"
        elif kind == "server":
            msg = f"HTTP 请求将重试：{func_name} 第 {attempt}/{total} 次失败（5xx={status_code}），{delay:.2f}s 后重试。建议：检查目标服务状态或稍后再试。"
        else:
            msg = f"HTTP 请求将重试：{func_name} 第 {attempt}/{total} 次失败（{exc_type}），{delay:.2f}s 后重试。建议：检查网络/代理/目标服务状态。"
        _logger.warn(
            msg,
            function=func_name,
            attempt=attempt,
            total=total,
            delay=delay,
            exc_type=exc_type,
            status_code=status_code,
        )

    def _warn_callback_once(label: str, *, func_name: str, callback_exc: Exception) -> None:
        _biz.warn_once(
            f"重试回调执行失败：{label} 在 {func_name} 抛出 {type(callback_exc).__name__}（{callback_exc}）。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议：检查回调实现，避免在回调里再次抛异常。",
            key=f"http_retry_cb|{label}|{func_name}|{type(callback_exc).__name__}",
            function=func_name,
            callback=label,
            callback_exc_type=type(callback_exc).__name__,
        )

    def decorator(func: F) -> F:
        func_name = getattr(func, "__name__", "<unknown>")

        def _warn_callback_failure(label: str, callback_exc: Exception) -> None:
            _warn_callback_once(label, func_name=func_name, callback_exc=callback_exc)

        def _pre_retry_check(exc: Exception) -> None:
            if not is_client_error(exc):
                return

            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            runtime_policy_details = _http_runtime_policy_details(
                error_code="http.retry.client_error",
                failure_stage="http_retry",
            )
            _logger.fail(
                f"HTTP 请求失败：{func_name} 返回 {status_code}（4xx 客户端错误），已停止重试。建议：检查请求参数/鉴权/URL 是否正确。",
                function=func_name,
                status_code=status_code,
                exc_type=type(exc).__name__,
                exc=exc,
                **runtime_policy_details,
            )
            raise attach_runtime_policy_details(
                ExternalServiceError(str(exc), cause=exc, error_code=runtime_policy_details["error_code"]),
                **runtime_policy_details,
            ) from exc

        def _log_retry_attempt(exc: Exception, attempt: int, total_attempts: int, delay: float) -> None:
            status_code = getattr(getattr(exc, "response", None), "status_code", None)

            if is_timeout_error(exc):
                _log_retry("timeout", func_name=func_name, attempt=attempt, total=total_attempts, delay=delay, exc=exc)
            elif is_connection_error(exc):
                _log_retry("connect", func_name=func_name, attempt=attempt, total=total_attempts, delay=delay, exc=exc)
            elif is_server_error(exc):
                _log_retry(
                    "server",
                    func_name=func_name,
                    attempt=attempt,
                    total=total_attempts,
                    delay=delay,
                    exc=exc,
                    status_code=status_code,
                )
            else:
                _log_retry("other", func_name=func_name, attempt=attempt, total=total_attempts, delay=delay, exc=exc)

        def _raise_final_failure(exc: Exception, total_attempts: int) -> Exception:
            runtime_policy_details = _http_runtime_policy_details(
                error_code="http.retry.exhausted",
                failure_stage="http_retry",
            )
            _logger.fail(
                f"HTTP 请求重试耗尽：{func_name} 连续失败 {total_attempts} 次，已放弃。建议：检查网络/代理/目标服务状态，并考虑降级或调大超时/重试次数。",
                function=func_name,
                max_retries=strategy.max_retries,
                last_exc_type=type(exc).__name__,
                exc=exc,
                **runtime_policy_details,
            )

            if is_timeout_error(exc) or is_connection_error(exc):
                return attach_runtime_policy_details(
                    NetworkError(str(exc), cause=exc, error_code=runtime_policy_details["error_code"]),
                    **runtime_policy_details,
                )
            return attach_runtime_policy_details(
                ExternalServiceError(str(exc), cause=exc, error_code=runtime_policy_details["error_code"]),
                **runtime_policy_details,
            )

        if inspect.iscoroutinefunction(func):

            @wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                return await execute_retry_async(
                    lambda: func(*args, **kwargs),
                    max_retries=strategy.max_retries,
                    should_retry=strategy.should_retry,
                    get_delay=strategy.get_delay,
                    log_retry=_log_retry_attempt,
                    warn_callback_failure=_warn_callback_failure,
                    raise_final_failure=_raise_final_failure,
                    on_retry=on_retry,
                    on_failure=on_failure,
                    pre_retry_hook=_pre_retry_check,
                    unexpected_state_factory=lambda: ExternalServiceError("Unexpected state in http retry logic"),
                )

            return async_wrapper  # type: ignore[return-value]

        @wraps(func)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            return execute_retry_sync(
                lambda: func(*args, **kwargs),
                max_retries=strategy.max_retries,
                should_retry=strategy.should_retry,
                get_delay=strategy.get_delay,
                log_retry=_log_retry_attempt,
                warn_callback_failure=_warn_callback_failure,
                raise_final_failure=_raise_final_failure,
                on_retry=on_retry,
                on_failure=on_failure,
                pre_retry_hook=_pre_retry_check,
                unexpected_state_factory=lambda: ExternalServiceError("Unexpected state in http retry logic"),
            )

        return sync_wrapper  # type: ignore[return-value]

    return decorator


def _warn_close_once(context_name: str, close_err: Exception) -> None:
    _biz.warn_once(
        f"HTTP 客户端关闭失败：{context_name} 关闭连接时抛出 {type(close_err).__name__}（{close_err}）。"
        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议：检查 client.close/aclose 是否可用，或排查资源泄漏。",
        key=f"http_close_fail|{context_name}|{type(close_err).__name__}",
        context=context_name,
        close_exc_type=type(close_err).__name__,
        exc_info=True,
    )


def _close_http_client_sync(client: Any) -> None:
    client.close()


async def _close_http_client_async(client: Any) -> None:
    if hasattr(client, "aclose"):
        await client.aclose()
    elif hasattr(client, "close"):
        close_result = client.close()
        if inspect.isawaitable(close_result):
            await close_result


def _build_http_safe_context_handlers(
    *,
    context_name: str,
    url: Optional[str],
    timeout: Optional[float],
) -> tuple[SafeContextHandler[Any], ...]:
    def _log_timeout(exc: Exception) -> None:
        runtime_policy_details = _http_runtime_policy_details_for_exception(
            exc,
            error_code="http.safe_context.timeout",
            failure_stage="http_safe_context",
        )
        _logger.fail(
            f"HTTP 请求超时：{context_name} 访问 {url or '<unknown>'} 超时（timeout={timeout}）。建议：检查网络/代理/目标服务延迟，必要时调大超时。",
            context=context_name,
            url=url,
            timeout=timeout,
            exc_type=type(exc).__name__,
            exc=exc,
            **runtime_policy_details,
        )

    def _log_connect(exc: Exception) -> None:
        runtime_policy_details = _http_runtime_policy_details_for_exception(
            exc,
            error_code="http.safe_context.connect_failed",
            failure_stage="http_safe_context",
        )
        _logger.fail(
            f"HTTP 连接失败：{context_name} 访问 {url or '<unknown>'} 连接错误。建议：检查 DNS/代理/目标服务可达性。",
            context=context_name,
            url=url,
            exc_type=type(exc).__name__,
            exc=exc,
            **runtime_policy_details,
        )

    def _log_status(exc: Exception) -> None:
        status_error = exc
        status_code = getattr(getattr(status_error, "response", None), "status_code", None)
        if status_code is not None and 400 <= status_code < 500:
            runtime_policy_details = _http_runtime_policy_details_for_exception(
                exc,
                error_code="http.safe_context.client_error",
                failure_stage="http_safe_context",
            )
            _logger.fail(
                f"HTTP 请求失败：{context_name} 访问 {url or '<unknown>'} 返回 {status_code}（4xx 客户端错误）。建议：检查请求参数/鉴权/URL 是否正确。",
                context=context_name,
                url=url,
                status_code=status_code,
                exc_type=type(exc).__name__,
                exc=exc,
                **runtime_policy_details,
            )
            return

        runtime_policy_details = _http_runtime_policy_details_for_exception(
            exc,
            error_code="http.safe_context.server_error",
            failure_stage="http_safe_context",
        )
        _logger.fail(
            f"HTTP 请求失败：{context_name} 访问 {url or '<unknown>'} 返回 {status_code}（5xx 服务器错误）。建议：检查目标服务状态或稍后再试。",
            context=context_name,
            url=url,
            status_code=status_code,
            exc_type=type(exc).__name__,
            exc=exc,
            **runtime_policy_details,
        )

    return (
        SafeContextHandler(
            predicate=is_timeout_error,
            map_exception=lambda exc: attach_runtime_policy_details(
                NetworkError(str(exc), cause=exc, error_code="http.safe_context.timeout"),
                **_http_runtime_policy_details_for_exception(
                    exc,
                    error_code="http.safe_context.timeout",
                    failure_stage="http_safe_context",
                ),
            ),
            on_exception=_log_timeout,
        ),
        SafeContextHandler(
            predicate=is_connection_error,
            map_exception=lambda exc: attach_runtime_policy_details(
                NetworkError(str(exc), cause=exc, error_code="http.safe_context.connect_failed"),
                **_http_runtime_policy_details_for_exception(
                    exc,
                    error_code="http.safe_context.connect_failed",
                    failure_stage="http_safe_context",
                ),
            ),
            on_exception=_log_connect,
        ),
        SafeContextHandler(
            predicate=lambda exc: isinstance(exc, httpx.HTTPStatusError),
            map_exception=lambda exc: attach_runtime_policy_details(
                ExternalServiceError(
                    str(exc),
                    cause=exc,
                    error_code=(
                        "http.safe_context.client_error"
                        if is_client_error(exc)
                        else "http.safe_context.server_error"
                    ),
                ),
                **_http_runtime_policy_details_for_exception(
                    exc,
                    error_code=(
                        "http.safe_context.client_error"
                        if is_client_error(exc)
                        else "http.safe_context.server_error"
                    ),
                    failure_stage="http_safe_context",
                ),
            ),
            on_exception=_log_status,
        ),
    )


def _log_http_safe_context_unexpected(exc: Exception, *, context_name: str, url: Optional[str]) -> None:
    runtime_policy_details = _http_runtime_policy_details(
        error_code="http.safe_context.unexpected",
        failure_stage="http_safe_context",
    )
    _logger.fail(
        f"HTTP 请求失败：{context_name} 访问 {url or '<unknown>'} 发生未预期异常（{type(exc).__name__}）。建议：查看 error traceback 并定位上游调用参数。",
        context=context_name,
        url=url,
        exc_type=type(exc).__name__,
        exc=exc,
        **runtime_policy_details,
    )


@contextmanager
def http_safe_context(
    client: Optional[Any] = None,
    *,
    close_on_error: bool = True,
    context_name: str = "http_operation",
    url: Optional[str] = None,
    timeout: Optional[float] = None,
) -> Generator[None, None, None]:
    """HTTP 安全上下文管理器。

    确保 HTTP 客户端在异常时正确关闭。

    Requirements: 8.1, 8.5
    """
    try:
        with safe_context_template(
            resource=client,
            close_on_error=close_on_error,
            close_resource=_close_http_client_sync,
            warn_close_failure=lambda close_err: _warn_close_once(context_name, close_err),
            handlers=_build_http_safe_context_handlers(
                context_name=context_name,
                url=url,
                timeout=timeout,
            ),
        ):
            yield
    except Exception as exc:
        if is_runtime_template_handled_exception(exc):
            raise
        _log_http_safe_context_unexpected(exc, context_name=context_name, url=url)
        raise


@asynccontextmanager
async def async_http_safe_context(
    client: Optional[Any] = None,
    *,
    close_on_error: bool = True,
    context_name: str = "http_operation",
    url: Optional[str] = None,
    timeout: Optional[float] = None,
):
    """异步 HTTP 安全上下文管理器。"""
    try:
        async with async_safe_context_template(
            resource=client,
            close_on_error=close_on_error,
            close_resource=_close_http_client_async,
            warn_close_failure=lambda close_err: _warn_close_once(context_name, close_err),
            handlers=_build_http_safe_context_handlers(
                context_name=context_name,
                url=url,
                timeout=timeout,
            ),
        ):
            yield
    except Exception as exc:
        if is_runtime_template_handled_exception(exc):
            raise
        _log_http_safe_context_unexpected(exc, context_name=context_name, url=url)
        raise
