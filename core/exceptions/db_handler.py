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

import inspect
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from functools import wraps
from typing import Any, Callable, Generator, Optional, Tuple, Type, TypeVar

from core.exceptions.base import DatabaseError, ExternalServiceError
from core.exceptions.policy import build_runtime_policy_details as build_registry_runtime_policy_details
from core.exceptions.recovery import RetryStrategy
from core.exceptions.runtime_template import (
    SafeContextHandler,
    async_safe_context_template,
    attach_runtime_policy_details,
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


def _db_runtime_policy_details(
    *,
    error_code: str,
    error_class: str = "真故障异常",
    handling_semantics: str = "fail-fast",
    failure_stage: str,
    trace_id: Optional[str] = None,
) -> dict[str, str]:
    return build_registry_runtime_policy_details(error_code, trace_id=trace_id)


def _db_runtime_policy_details_for_exception(
    exc: Exception,
    *,
    error_code: str,
    failure_stage: str,
) -> dict[str, str]:
    cached = getattr(exc, "_runtime_policy_details", None)
    if isinstance(cached, dict):
        return {key: str(value) for key, value in cached.items()}
    details = _db_runtime_policy_details(error_code=error_code, failure_stage=failure_stage)
    try:
        vars(exc)["_runtime_policy_details"] = details
    except Exception as marker_exc:
        _biz.detail(
            "ℹ️ 数据库异常 runtime policy 缓存失败：将继续使用当前字段。",
            error=type(marker_exc).__name__,
        )
    return details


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

        def _pre_retry_check(exc: Exception) -> None:
            if not is_integrity_error(exc):
                return

            runtime_policy_details = _db_runtime_policy_details(
                error_code="db.retry.integrity_failed",
                failure_stage="db_retry",
            )
            _logger.fail(
                f"数据库写入失败：{func_name} 触发完整性错误（{type(exc).__name__}），已停止重试。"
                "建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "建议：检查唯一约束/外键约束与写入数据是否合法。",
                function=func_name,
                exc_type=type(exc).__name__,
                exc=exc,
                **runtime_policy_details,
            )
            raise attach_runtime_policy_details(
                DatabaseError(str(exc), cause=exc, error_code=runtime_policy_details["error_code"]),
                **runtime_policy_details,
            ) from exc

        def _log_retry_attempt(exc: Exception, attempt: int, total_attempts: int, delay: float) -> None:
            _logger.warn(
                f"数据库操作将重试：{func_name} 第 {attempt}/{total_attempts} 次失败（{type(exc).__name__}），{delay:.2f}s 后重试。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "建议：如频繁出现 database is locked，请检查并发写入或加大超时/退避。",
                function=func_name,
                attempt=attempt,
                total=total_attempts,
                delay=delay,
                exc_type=type(exc).__name__,
            )

        def _raise_final_failure(exc: Exception, total_attempts: int) -> Exception:
            runtime_policy_details = _db_runtime_policy_details(
                error_code="db.retry.exhausted",
                failure_stage="db_retry",
            )
            _logger.fail(
                f"数据库操作重试耗尽：{func_name} 连续失败 {total_attempts} 次，已放弃。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "建议：检查数据库连接/磁盘/锁竞争，并考虑降级或重启服务。",
                function=func_name,
                max_retries=strategy.max_retries,
                last_exc_type=type(exc).__name__,
                exc=exc,
                **runtime_policy_details,
            )
            return attach_runtime_policy_details(
                DatabaseError(str(exc), cause=exc, error_code=runtime_policy_details["error_code"]),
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
                    warn_callback_failure=lambda label, callback_exc: _warn_callback_once(
                        label,
                        func_name=func_name,
                        callback_exc=callback_exc,
                    ),
                    raise_final_failure=_raise_final_failure,
                    on_retry=on_retry,
                    on_failure=on_failure,
                    pre_retry_hook=_pre_retry_check,
                    unexpected_state_factory=lambda: ExternalServiceError("Unexpected state in db retry logic"),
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
                warn_callback_failure=lambda label, callback_exc: _warn_callback_once(
                    label,
                    func_name=func_name,
                    callback_exc=callback_exc,
                ),
                raise_final_failure=_raise_final_failure,
                on_retry=on_retry,
                on_failure=on_failure,
                pre_retry_hook=_pre_retry_check,
                unexpected_state_factory=lambda: ExternalServiceError("Unexpected state in db retry logic"),
            )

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


def _warn_context_callback_once(context_name: str, label: str, callback_exc: Exception) -> None:
    _biz.warn_once(
        f"安全上下文回调执行失败：{label} 在 {context_name} 抛出 {type(callback_exc).__name__}（{callback_exc}）。"
        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议：检查回调实现，避免在回调里再次抛异常。",
        key=f"db_safe_context_cb|{label}|{context_name}|{type(callback_exc).__name__}",
        context=context_name,
        callback=label,
        callback_exc_type=type(callback_exc).__name__,
        exc_info=True,
    )


def _close_db_connection_sync(connection: Any) -> None:
    connection.close()


async def _close_db_connection_async(connection: Any) -> None:
    if hasattr(connection, "close"):
        close_result = connection.close()
        if inspect.isawaitable(close_result):
            await close_result


def _build_db_safe_context_handlers(*, context_name: str) -> tuple[SafeContextHandler[Any], ...]:
    def _log_integrity_error(exc: Exception) -> None:
        runtime_policy_details = _db_runtime_policy_details_for_exception(
            exc,
            error_code="db.safe_context.integrity_failed",
            failure_stage="db_safe_context",
        )
        _logger.fail(
            f"数据库操作失败：{context_name} 触发完整性错误（{type(exc).__name__}）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议：检查唯一约束/外键约束与写入数据是否合法。",
            context=context_name,
            exc_type=type(exc).__name__,
            exc=exc,
            **runtime_policy_details,
        )

    def _log_recoverable_error(exc: Exception) -> None:
        runtime_policy_details = _db_runtime_policy_details_for_exception(
            exc,
            error_code="db.safe_context.retryable_failed",
            failure_stage="db_safe_context",
        )
        _logger.fail(
            f"数据库操作失败：{context_name} 发生可恢复错误（{type(exc).__name__}）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议：检查锁竞争/磁盘 I/O/连接可用性。",
            context=context_name,
            exc_type=type(exc).__name__,
            exc=exc,
            **runtime_policy_details,
        )

    return (
        SafeContextHandler(
            predicate=lambda exc: isinstance(exc, sqlite3.IntegrityError),
            map_exception=lambda exc: attach_runtime_policy_details(
                DatabaseError(str(exc), cause=exc, error_code="db.safe_context.integrity_failed"),
                **_db_runtime_policy_details_for_exception(
                    exc,
                    error_code="db.safe_context.integrity_failed",
                    failure_stage="db_safe_context",
                ),
            ),
            on_exception=_log_integrity_error,
        ),
        SafeContextHandler(
            predicate=lambda exc: is_retryable_db_exception(exc) or isinstance(exc, sqlite3.DatabaseError),
            map_exception=lambda exc: attach_runtime_policy_details(
                DatabaseError(str(exc), cause=exc, error_code="db.safe_context.retryable_failed"),
                **_db_runtime_policy_details_for_exception(
                    exc,
                    error_code="db.safe_context.retryable_failed",
                    failure_stage="db_safe_context",
                ),
            ),
            on_exception=_log_recoverable_error,
        ),
    )


def _log_db_safe_context_unexpected(exc: Exception, *, context_name: str) -> None:
    runtime_policy_details = _db_runtime_policy_details(
        error_code="db.safe_context.unexpected",
        failure_stage="db_safe_context",
    )
    _logger.fail(
        f"数据库操作失败：{context_name} 发生未预期异常（{type(exc).__name__}）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
        "建议：查看 error traceback 并定位上游调用参数。",
        context=context_name,
        exc_type=type(exc).__name__,
        exc=exc,
        **runtime_policy_details,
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
        with safe_context_template(
            resource=connection,
            close_on_error=close_on_error,
            close_resource=_close_db_connection_sync,
            warn_close_failure=lambda close_err: _warn_close_once(context_name, close_err),
            warn_callback_failure=lambda label, callback_exc: _warn_context_callback_once(
                context_name,
                label,
                callback_exc,
            ),
            handlers=_build_db_safe_context_handlers(context_name=context_name),
        ):
            yield
    except Exception as exc:
        if is_runtime_template_handled_exception(exc):
            raise
        _log_db_safe_context_unexpected(exc, context_name=context_name)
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
        async with async_safe_context_template(
            resource=connection,
            close_on_error=close_on_error,
            close_resource=_close_db_connection_async,
            warn_close_failure=lambda close_err: _warn_close_once(context_name, close_err),
            warn_callback_failure=lambda label, callback_exc: _warn_context_callback_once(
                context_name,
                label,
                callback_exc,
            ),
            handlers=_build_db_safe_context_handlers(context_name=context_name),
        ):
            yield
    except Exception as exc:
        if is_runtime_template_handled_exception(exc):
            raise
        _log_db_safe_context_unexpected(exc, context_name=context_name)
        raise
