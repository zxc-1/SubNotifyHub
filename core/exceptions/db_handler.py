"""数据库异常处理模块。

提供专门的数据库异常处理逻辑，包括：
- 可恢复错误重试（指数退避）
- 完整性错误不重试
- 确保连接正确关闭

人话版业务日志要求：
- 每次重试：⚠️ [操作描述]：[详细说明]。[建议/后续步骤]
- 最终失败：❌ [操作描述]：[详细说明]。[建议/后续步骤]
- 任何被吞掉的异常（回调/关闭连接失败）必须有默认可见日志（建议使用 warn_once 防刷屏）。

Requirements: 7.1, 7.2, 7.3, 7.4
"""

from __future__ import annotations

import asyncio
import inspect
import sqlite3
import time
from contextlib import asynccontextmanager, contextmanager
from functools import wraps
from typing import Any, Callable, Generator, Optional, Tuple, Type, TypeVar

from core.exceptions.base import DatabaseError, ExternalServiceError
from core.exceptions.recovery import RetryStrategy
from core.logging import get_biz_logger, get_biz_logger_adapter

T = TypeVar("T")
F = TypeVar("F", bound=Callable[..., Any])

_logger = get_biz_logger(__name__)
_biz = get_biz_logger_adapter(__name__)


RETRYABLE_DB_EXCEPTIONS: Tuple[Type[Exception], ...] = (
    sqlite3.OperationalError,
    sqlite3.InterfaceError,
    ConnectionError,
    TimeoutError,
)

NON_RETRYABLE_DB_EXCEPTIONS: Tuple[Type[Exception], ...] = (
    sqlite3.IntegrityError,
    sqlite3.ProgrammingError,
    sqlite3.DataError,
)


def is_retryable_db_exception(exc: Exception) -> bool:
    if isinstance(exc, NON_RETRYABLE_DB_EXCEPTIONS):
        return False
    if isinstance(exc, RETRYABLE_DB_EXCEPTIONS):
        if isinstance(exc, sqlite3.OperationalError):
            error_msg = str(exc).lower()
            retryable_patterns = [
                "database is locked",
                "unable to open database",
                "disk i/o error",
                "connection",
                "timeout",
            ]
            return any(pattern in error_msg for pattern in retryable_patterns)
        return True
    return False


def is_integrity_error(exc: Exception) -> bool:
    return isinstance(exc, sqlite3.IntegrityError)


class DatabaseRetryStrategy(RetryStrategy):
    """数据库专用重试策略。"""

    def __init__(self, max_retries: int = 3, backoff_base: float = 0.5, backoff_max: float = 10.0) -> None:
        super().__init__(
            max_retries=max_retries,
            backoff_base=backoff_base,
            backoff_max=backoff_max,
            retryable_exceptions=RETRYABLE_DB_EXCEPTIONS,
        )

    def should_retry(self, exc: Exception, attempt: int) -> bool:
        if attempt >= self.max_retries:
            return False
        return is_retryable_db_exception(exc)


def with_db_retry(
    *,
    strategy: Optional[DatabaseRetryStrategy] = None,
    on_retry: Optional[Callable[[Exception, int], None]] = None,
    on_failure: Optional[Callable[[Exception], None]] = None,
) -> Callable[[F], F]:
    """数据库操作重试装饰器。"""

    if strategy is None:
        strategy = DatabaseRetryStrategy()

    def _warn_callback_once(label: str, *, func_name: str, callback_exc: Exception) -> None:
        _biz.warn_once(
            f"重试回调执行失败：{label} 在 {func_name} 抛出 {type(callback_exc).__name__}（{callback_exc}）。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议：检查回调实现，避免在回调里再次抛异常。",
            key=f"db_retry_cb|{label}|{func_name}|{type(callback_exc).__name__}",
            function=func_name,
            callback=label,
            callback_exc_type=type(callback_exc).__name__,
            exc_info=True,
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

                        if is_integrity_error(e):
                            _logger.fail(
                                f"数据库写入失败：{func_name} 触发完整性错误（{type(e).__name__}），已停止重试。"
                                "建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                                "建议：检查唯一约束/外键约束与写入数据是否合法。",
                                function=func_name,
                                exc_type=type(e).__name__,
                                exc=e,
                            )
                            raise DatabaseError(str(e), cause=e) from e

                        if not strategy.should_retry(e, attempt0):
                            break

                        delay = strategy.get_delay(attempt0)
                        _logger.warn(
                            f"数据库操作将重试：{func_name} 第 {attempt}/{total_attempts} 次失败（{type(e).__name__}），{delay:.2f}s 后重试。"
                            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                            "建议：如频繁出现 database is locked，请检查并发写入或加大超时/退避。",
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
                        f"数据库操作重试耗尽：{func_name} 连续失败 {total_attempts} 次，已放弃。"
                        "建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                        "建议：检查数据库连接/磁盘/锁竞争，并考虑降级或重启服务。",
                        function=func_name,
                        max_retries=strategy.max_retries,
                        last_exc_type=type(last_exception).__name__,
                        exc=last_exception,
                    )
                    raise DatabaseError(str(last_exception), cause=last_exception)

                raise ExternalServiceError("Unexpected state in db retry logic")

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

                    if is_integrity_error(e):
                        _logger.fail(
                            f"数据库写入失败：{func_name} 触发完整性错误（{type(e).__name__}），已停止重试。"
                            "建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                            "建议：检查唯一约束/外键约束与写入数据是否合法。",
                            function=func_name,
                            exc_type=type(e).__name__,
                            exc=e,
                        )
                        raise DatabaseError(str(e), cause=e) from e

                    if not strategy.should_retry(e, attempt0):
                        break

                    delay = strategy.get_delay(attempt0)
                    _logger.warn(
                        f"数据库操作将重试：{func_name} 第 {attempt}/{total_attempts} 次失败（{type(e).__name__}），{delay:.2f}s 后重试。"
                        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                        "建议：如频繁出现 database is locked，请检查并发写入或加大超时/退避。",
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
                    f"数据库操作重试耗尽：{func_name} 连续失败 {total_attempts} 次，已放弃。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                    "建议：检查数据库连接/磁盘/锁竞争，并考虑降级或重启服务。",
                    function=func_name,
                    max_retries=strategy.max_retries,
                    last_exc_type=type(last_exception).__name__,
                    exc=last_exception,
                )
                raise DatabaseError(str(last_exception), cause=last_exception)

            raise ExternalServiceError("Unexpected state in db retry logic")

        return sync_wrapper  # type: ignore[return-value]

    return decorator


def _warn_close_once(context_name: str, close_err: Exception) -> None:
    _biz.warn_once(
        f"数据库连接关闭失败：{context_name} 关闭连接时抛出 {type(close_err).__name__}（{close_err}）。"
        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议：检查 connection.close 是否可用，或排查连接泄漏。",
        key=f"db_close_fail|{context_name}|{type(close_err).__name__}",
        context=context_name,
        close_exc_type=type(close_err).__name__,
        exc_info=True,
    )


@contextmanager
def db_safe_context(
    connection: Optional[Any] = None,
    *,
    close_on_error: bool = True,
    context_name: str = "db_operation",
) -> Generator[None, None, None]:
    """数据库安全上下文管理器。"""

    try:
        yield

    except sqlite3.IntegrityError as e:
        _logger.fail(
            f"数据库操作失败：{context_name} 触发完整性错误（{type(e).__name__}）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议：检查唯一约束/外键约束与写入数据是否合法。",
            context=context_name,
            exc_type=type(e).__name__,
            exc=e,
        )
        if close_on_error and connection is not None:
            try:
                connection.close()
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
        raise DatabaseError(str(e), cause=e) from e

    except (sqlite3.OperationalError, sqlite3.DatabaseError) as e:
        _logger.fail(
            f"数据库操作失败：{context_name} 发生可恢复错误（{type(e).__name__}）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议：检查锁竞争/磁盘 I/O/连接可用性。",
            context=context_name,
            exc_type=type(e).__name__,
            exc=e,
        )
        if close_on_error and connection is not None:
            try:
                connection.close()
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
        raise DatabaseError(str(e), cause=e) from e

    except Exception as e:
        _logger.fail(
            f"数据库操作失败：{context_name} 发生未预期异常（{type(e).__name__}）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议：查看 error traceback 并定位上游调用参数。",
            context=context_name,
            exc_type=type(e).__name__,
            exc=e,
        )
        if close_on_error and connection is not None:
            try:
                connection.close()
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
        raise


@asynccontextmanager
async def async_db_safe_context(
    connection: Optional[Any] = None,
    *,
    close_on_error: bool = True,
    context_name: str = "db_operation",
):
    """异步数据库安全上下文管理器。"""

    try:
        yield

    except sqlite3.IntegrityError as e:
        _logger.fail(
            f"数据库操作失败：{context_name} 触发完整性错误（{type(e).__name__}）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议：检查唯一约束/外键约束与写入数据是否合法。",
            context=context_name,
            exc_type=type(e).__name__,
            exc=e,
        )
        if close_on_error and connection is not None:
            try:
                if hasattr(connection, "close"):
                    close_result = connection.close()
                    if asyncio.iscoroutine(close_result):
                        await close_result
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
        raise DatabaseError(str(e), cause=e) from e

    except (sqlite3.OperationalError, sqlite3.DatabaseError) as e:
        _logger.fail(
            f"数据库操作失败：{context_name} 发生可恢复错误（{type(e).__name__}）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议：检查锁竞争/磁盘 I/O/连接可用性。",
            context=context_name,
            exc_type=type(e).__name__,
            exc=e,
        )
        if close_on_error and connection is not None:
            try:
                if hasattr(connection, "close"):
                    close_result = connection.close()
                    if asyncio.iscoroutine(close_result):
                        await close_result
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
        raise DatabaseError(str(e), cause=e) from e

    except Exception as e:
        _logger.fail(
            f"数据库操作失败：{context_name} 发生未预期异常（{type(e).__name__}）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议：查看 error traceback 并定位上游调用参数。",
            context=context_name,
            exc_type=type(e).__name__,
            exc=e,
        )
        if close_on_error and connection is not None:
            try:
                if hasattr(connection, "close"):
                    close_result = connection.close()
                    if asyncio.iscoroutine(close_result):
                        await close_result
            except Exception as close_err:
                _warn_close_once(context_name, close_err)
        raise
