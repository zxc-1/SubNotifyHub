"""HTTP 异常处理模块。

提供专门的 HTTP 异常处理逻辑，包括：
- 超时/连接错误重试（指数退避）
- 4xx 错误不重试
- 5xx 错误重试
- 确保连接正确关闭

Requirements: 8.1, 8.2, 8.3, 8.4, 8.5
"""

from __future__ import annotations

import asyncio
import inspect
import time
from contextlib import asynccontextmanager, contextmanager
from functools import wraps
from typing import Any, Callable, Generator, Optional, Tuple, Type, TypeVar

import httpx

from core.exceptions.base import ExternalServiceError, NetworkError
from core.exceptions.recovery import RetryStrategy
from core.logging import get_biz_logger, get_biz_logger_adapter

T = TypeVar("T")
F = TypeVar("F", bound=Callable[..., Any])

_logger = get_biz_logger(__name__)
_biz = get_biz_logger_adapter(__name__)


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

        if inspect.iscoroutinefunction(func):

            @wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                last_exception: Optional[Exception] = None
                total_attempts = strategy.max_retries + 1

                for attempt0 in range(total_attempts):
                    attempt = attempt0 + 1
                    try:
                        return await func(*args, **kwargs)
                    except Exception as e:
                        last_exception = e

                        if is_client_error(e):
                            status_code = getattr(getattr(e, "response", None), "status_code", None)
                            _logger.fail(
                                f"HTTP 请求失败：{func_name} 返回 {status_code}（4xx 客户端错误），已停止重试。建议：检查请求参数/鉴权/URL 是否正确。",
                                function=func_name,
                                status_code=status_code,
                                exc_type=type(e).__name__,
                                exc=e,
                            )
                            raise ExternalServiceError(str(e), cause=e) from e

                        if not strategy.should_retry(e, attempt0):
                            break

                        delay = strategy.get_delay(attempt0)
                        status_code = getattr(getattr(e, "response", None), "status_code", None)

                        if is_timeout_error(e):
                            _log_retry("timeout", func_name=func_name, attempt=attempt, total=total_attempts, delay=delay, exc=e)
                        elif is_connection_error(e):
                            _log_retry("connect", func_name=func_name, attempt=attempt, total=total_attempts, delay=delay, exc=e)
                        elif is_server_error(e):
                            _log_retry("server", func_name=func_name, attempt=attempt, total=total_attempts, delay=delay, exc=e, status_code=status_code)
                        else:
                            _log_retry("other", func_name=func_name, attempt=attempt, total=total_attempts, delay=delay, exc=e)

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
                        f"HTTP 请求重试耗尽：{func_name} 连续失败 {total_attempts} 次，已放弃。"
                        "建议：检查网络/代理/目标服务状态，并考虑降级或调大超时/重试次数。",
                        function=func_name,
                        max_retries=strategy.max_retries,
                        last_exc_type=type(last_exception).__name__,
                        exc=last_exception,
                    )

                    if is_timeout_error(last_exception) or is_connection_error(last_exception):
                        raise NetworkError(str(last_exception), cause=last_exception)
                    raise ExternalServiceError(str(last_exception), cause=last_exception)

                raise ExternalServiceError("Unexpected state in http retry logic")

            return async_wrapper  # type: ignore[return-value]

        @wraps(func)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            last_exception: Optional[Exception] = None
            total_attempts = strategy.max_retries + 1

            for attempt0 in range(total_attempts):
                attempt = attempt0 + 1
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    last_exception = e

                    if is_client_error(e):
                        status_code = getattr(getattr(e, "response", None), "status_code", None)
                        _logger.fail(
                            f"HTTP 请求失败：{func_name} 返回 {status_code}（4xx 客户端错误），已停止重试。建议：检查请求参数/鉴权/URL 是否正确。",
                            function=func_name,
                            status_code=status_code,
                            exc_type=type(e).__name__,
                            exc=e,
                        )
                        raise ExternalServiceError(str(e), cause=e) from e

                    if not strategy.should_retry(e, attempt0):
                        break

                    delay = strategy.get_delay(attempt0)
                    status_code = getattr(getattr(e, "response", None), "status_code", None)

                    if is_timeout_error(e):
                        _log_retry("timeout", func_name=func_name, attempt=attempt, total=total_attempts, delay=delay, exc=e)
                    elif is_connection_error(e):
                        _log_retry("connect", func_name=func_name, attempt=attempt, total=total_attempts, delay=delay, exc=e)
                    elif is_server_error(e):
                        _log_retry("server", func_name=func_name, attempt=attempt, total=total_attempts, delay=delay, exc=e, status_code=status_code)
                    else:
                        _log_retry("other", func_name=func_name, attempt=attempt, total=total_attempts, delay=delay, exc=e)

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
                    f"HTTP 请求重试耗尽：{func_name} 连续失败 {total_attempts} 次，已放弃。建议：检查网络/代理/目标服务状态，并考虑降级或调大超时/重试次数。",
                    function=func_name,
                    max_retries=strategy.max_retries,
                    last_exc_type=type(last_exception).__name__,
                    exc=last_exception,
                )

                if is_timeout_error(last_exception) or is_connection_error(last_exception):
                    raise NetworkError(str(last_exception), cause=last_exception)
                raise ExternalServiceError(str(last_exception), cause=last_exception)

            raise ExternalServiceError("Unexpected state in http retry logic")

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
        yield
    except httpx.TimeoutException as e:
        _logger.fail(
            f"HTTP 请求超时：{context_name} 访问 {url or '<unknown>'} 超时（timeout={timeout}）。建议：检查网络/代理/目标服务延迟，必要时调大超时。",
            context=context_name,
            url=url,
            timeout=timeout,
            exc_type=type(e).__name__,
            exc=e,
        )
        if close_on_error and client is not None:
            try:
                client.close()
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
        raise NetworkError(str(e), cause=e) from e

    except httpx.ConnectError as e:
        _logger.fail(
            f"HTTP 连接失败：{context_name} 访问 {url or '<unknown>'} 连接错误。建议：检查 DNS/代理/目标服务可达性。",
            context=context_name,
            url=url,
            exc_type=type(e).__name__,
            exc=e,
        )
        if close_on_error and client is not None:
            try:
                client.close()
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
        raise NetworkError(str(e), cause=e) from e

    except httpx.HTTPStatusError as e:
        status_code = e.response.status_code
        if 400 <= status_code < 500:
            _logger.fail(
                f"HTTP 请求失败：{context_name} 访问 {url or '<unknown>'} 返回 {status_code}（4xx 客户端错误）。建议：检查请求参数/鉴权/URL 是否正确。",
                context=context_name,
                url=url,
                status_code=status_code,
                exc_type=type(e).__name__,
                exc=e,
            )
        else:
            _logger.fail(
                f"HTTP 请求失败：{context_name} 访问 {url or '<unknown>'} 返回 {status_code}（5xx 服务器错误）。建议：检查目标服务状态或稍后再试。",
                context=context_name,
                url=url,
                status_code=status_code,
                exc_type=type(e).__name__,
                exc=e,
            )
        if close_on_error and client is not None:
            try:
                client.close()
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
        raise ExternalServiceError(str(e), cause=e) from e

    except Exception as e:
        _logger.fail(
            f"HTTP 请求失败：{context_name} 访问 {url or '<unknown>'} 发生未预期异常（{type(e).__name__}）。建议：查看 error traceback 并定位上游调用参数。",
            context=context_name,
            url=url,
            exc_type=type(e).__name__,
            exc=e,
        )
        if close_on_error and client is not None:
            try:
                client.close()
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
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
        yield
    except httpx.TimeoutException as e:
        _logger.fail(
            f"HTTP 请求超时：{context_name} 访问 {url or '<unknown>'} 超时（timeout={timeout}）。建议：检查网络/代理/目标服务延迟，必要时调大超时。",
            context=context_name,
            url=url,
            timeout=timeout,
            exc_type=type(e).__name__,
            exc=e,
        )
        if close_on_error and client is not None:
            try:
                if hasattr(client, "aclose"):
                    await client.aclose()
                elif hasattr(client, "close"):
                    close_result = client.close()
                    if asyncio.iscoroutine(close_result):
                        await close_result
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
        raise NetworkError(str(e), cause=e) from e

    except httpx.ConnectError as e:
        _logger.fail(
            f"HTTP 连接失败：{context_name} 访问 {url or '<unknown>'} 连接错误。建议：检查 DNS/代理/目标服务可达性。",
            context=context_name,
            url=url,
            exc_type=type(e).__name__,
            exc=e,
        )
        if close_on_error and client is not None:
            try:
                if hasattr(client, "aclose"):
                    await client.aclose()
                elif hasattr(client, "close"):
                    close_result = client.close()
                    if asyncio.iscoroutine(close_result):
                        await close_result
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
        raise NetworkError(str(e), cause=e) from e

    except httpx.HTTPStatusError as e:
        status_code = e.response.status_code
        if 400 <= status_code < 500:
            _logger.fail(
                f"HTTP 请求失败：{context_name} 访问 {url or '<unknown>'} 返回 {status_code}（4xx 客户端错误）。建议：检查请求参数/鉴权/URL 是否正确。",
                context=context_name,
                url=url,
                status_code=status_code,
                exc_type=type(e).__name__,
                exc=e,
            )
        else:
            _logger.fail(
                f"HTTP 请求失败：{context_name} 访问 {url or '<unknown>'} 返回 {status_code}（5xx 服务器错误）。建议：检查目标服务状态或稍后再试。",
                context=context_name,
                url=url,
                status_code=status_code,
                exc_type=type(e).__name__,
                exc=e,
            )
        if close_on_error and client is not None:
            try:
                if hasattr(client, "aclose"):
                    await client.aclose()
                elif hasattr(client, "close"):
                    close_result = client.close()
                    if asyncio.iscoroutine(close_result):
                        await close_result
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
        raise ExternalServiceError(str(e), cause=e) from e

    except Exception as e:
        _logger.fail(
            f"HTTP 请求失败：{context_name} 访问 {url or '<unknown>'} 发生未预期异常（{type(e).__name__}）。建议：查看 error traceback 并定位上游调用参数。",
            context=context_name,
            url=url,
            exc_type=type(e).__name__,
            exc=e,
        )
        if close_on_error and client is not None:
            try:
                if hasattr(client, "aclose"):
                    await client.aclose()
                elif hasattr(client, "close"):
                    close_result = client.close()
                    if asyncio.iscoroutine(close_result):
                        await close_result
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
        raise
