"""异常处理 runtime 骨架模板。

只收敛共享的运行时骨架：
- retry 循环
- callback fail-open
- close best-effort
- sync/async safe_context 骨架

领域模块仍负责：
- 异常分类
- 日志文案
- 最终异常映射
"""

from __future__ import annotations

import asyncio
import time
import uuid
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from typing import Any, AsyncGenerator, Awaitable, Callable, Generator, Generic, Optional, Sequence, TypeVar

from core.logging import get_biz_logger

T = TypeVar("T")
R = TypeVar("R")
E = TypeVar("E", bound=Exception)

ShouldRetry = Callable[[Exception, int], bool]
GetDelay = Callable[[int], float]
LogRetry = Callable[[Exception, int, int, float], None]
WarnCallbackFailure = Callable[[str, Exception], None]
RaiseFinalFailure = Callable[[Exception, int], Exception]
UnexpectedStateFactory = Callable[[], Exception]
PreRetryHook = Callable[[Exception], None]
CloseResourceSync = Callable[[R], None]
CloseResourceAsync = Callable[[R], Awaitable[None]]
ExceptionPredicate = Callable[[Exception], bool]
MapException = Callable[[Exception], Exception]
LogException = Callable[[Exception], None]

_HANDLED_MARKER = "__runtime_template_handled__"
RUNTIME_POLICY_FIELD_NAMES = (
    "error_code",
    "error_category",
    "error_class",
    "handling_semantics",
    "failure_stage",
    "trace_id",
)
biz = get_biz_logger(__name__)


@dataclass(frozen=True)
class SafeContextHandler(Generic[R]):
    """safe context 的领域处理规则。"""

    predicate: ExceptionPredicate
    map_exception: MapException
    on_exception: Optional[LogException] = None


def build_runtime_policy_details(
    *,
    error_code: str,
    error_category: str,
    error_class: str,
    handling_semantics: str,
    failure_stage: str,
    trace_id: Optional[str] = None,
) -> dict[str, str]:
    """构建稳定的 runtime policy 结构化字段。"""

    resolved_trace_id = str(trace_id or uuid.uuid4().hex[:12])
    return {
        "error_code": str(error_code),
        "error_category": str(error_category),
        "error_class": str(error_class),
        "handling_semantics": str(handling_semantics),
        "failure_stage": str(failure_stage),
        "trace_id": resolved_trace_id,
    }


def attach_runtime_policy_details(exc: E, **details: Any) -> E:
    """把 runtime policy 字段挂到异常对象上，供日志/响应复用。"""

    runtime_details = {key: value for key, value in details.items() if key in RUNTIME_POLICY_FIELD_NAMES}
    for key, value in runtime_details.items():
        try:
            setattr(exc, key, value)
        except Exception as marker_exc:
            biz.detail(
                "ℹ️ runtime policy 字段写入异常对象失败：将继续保留原始异常。",
                field=key,
                error=type(marker_exc).__name__,
            )

    context = getattr(exc, "context", None)
    if isinstance(context, dict):
        context.update(runtime_details)
        return exc

    try:
        vars(exc)["context"] = dict(runtime_details)
    except Exception as marker_exc:
        biz.detail(
            "ℹ️ runtime policy context 写入失败：异常对象不支持附加上下文。",
            error=type(marker_exc).__name__,
        )
    return exc


def execute_retry_sync(
    operation: Callable[[], T],
    *,
    max_retries: int,
    should_retry: ShouldRetry,
    get_delay: GetDelay,
    log_retry: LogRetry,
    warn_callback_failure: WarnCallbackFailure,
    raise_final_failure: RaiseFinalFailure,
    on_retry: Optional[Callable[[Exception, int], None]] = None,
    on_failure: Optional[Callable[[Exception], None]] = None,
    unexpected_state_factory: UnexpectedStateFactory,
    pre_retry_hook: Optional[PreRetryHook] = None,
) -> T:
    """执行同步重试骨架。"""

    last_exception: Optional[Exception] = None
    total_attempts = max_retries + 1

    for attempt0 in range(total_attempts):
        attempt = attempt0 + 1
        try:
            return operation()
        except Exception as exc:
            last_exception = exc

            if pre_retry_hook is not None:
                pre_retry_hook(exc)

            if not should_retry(exc, attempt0):
                break

            delay = get_delay(attempt0)
            log_retry(exc, attempt, total_attempts, delay)

            if on_retry is not None:
                try:
                    on_retry(exc, attempt0)
                except Exception as callback_exc:
                    warn_callback_failure("on_retry", callback_exc)

            time.sleep(delay)

    if last_exception is not None:
        if on_failure is not None:
            try:
                on_failure(last_exception)
            except Exception as callback_exc:
                warn_callback_failure("on_failure", callback_exc)

        raise raise_final_failure(last_exception, total_attempts) from last_exception

    raise unexpected_state_factory()


async def execute_retry_async(
    operation: Callable[[], Awaitable[T]],
    *,
    max_retries: int,
    should_retry: ShouldRetry,
    get_delay: GetDelay,
    log_retry: LogRetry,
    warn_callback_failure: WarnCallbackFailure,
    raise_final_failure: RaiseFinalFailure,
    on_retry: Optional[Callable[[Exception, int], None]] = None,
    on_failure: Optional[Callable[[Exception], None]] = None,
    unexpected_state_factory: UnexpectedStateFactory,
    pre_retry_hook: Optional[PreRetryHook] = None,
) -> T:
    """执行异步重试骨架。"""

    last_exception: Optional[Exception] = None
    total_attempts = max_retries + 1

    for attempt0 in range(total_attempts):
        attempt = attempt0 + 1
        try:
            return await operation()
        except Exception as exc:
            last_exception = exc

            if pre_retry_hook is not None:
                pre_retry_hook(exc)

            if not should_retry(exc, attempt0):
                break

            delay = get_delay(attempt0)
            log_retry(exc, attempt, total_attempts, delay)

            if on_retry is not None:
                try:
                    on_retry(exc, attempt0)
                except Exception as callback_exc:
                    warn_callback_failure("on_retry", callback_exc)

            await asyncio.sleep(delay)

    if last_exception is not None:
        if on_failure is not None:
            try:
                on_failure(last_exception)
            except Exception as callback_exc:
                warn_callback_failure("on_failure", callback_exc)

        raise raise_final_failure(last_exception, total_attempts) from last_exception

    raise unexpected_state_factory()


def is_runtime_template_handled_exception(exc: BaseException) -> bool:
    """判断异常是否由 runtime template 映射产生。"""

    return bool(getattr(exc, _HANDLED_MARKER, False))


def _mark_handled_exception(exc: Exception) -> Exception:
    try:
        setattr(exc, _HANDLED_MARKER, True)
    except Exception as marker_exc:
        biz.detail(
            "ℹ️ runtime template handled marker 写入失败：异常对象不支持附加运行时标记，将继续按未标记路径处理。",
            marker=_HANDLED_MARKER,
            error=type(marker_exc).__name__,
        )
    return exc


def _close_resource_sync(
    *,
    resource: Optional[R],
    close_on_error: bool,
    close_resource: CloseResourceSync[R],
    warn_close_failure: Callable[[Exception], None],
) -> None:
    if not close_on_error or resource is None:
        return

    try:
        close_resource(resource)
    except Exception as close_exc:
        warn_close_failure(close_exc)


async def _close_resource_async(
    *,
    resource: Optional[R],
    close_on_error: bool,
    close_resource: CloseResourceAsync[R],
    warn_close_failure: Callable[[Exception], None],
) -> None:
    if not close_on_error or resource is None:
        return

    try:
        await close_resource(resource)
    except Exception as close_exc:
        warn_close_failure(close_exc)


@contextmanager
def safe_context_template(
    *,
    resource: Optional[R],
    close_on_error: bool,
    close_resource: CloseResourceSync[R],
    warn_close_failure: Callable[[Exception], None],
    warn_callback_failure: Optional[WarnCallbackFailure] = None,
    handlers: Sequence[SafeContextHandler[R]],
) -> Generator[None, None, None]:
    """执行同步 safe context 骨架。"""

    try:
        yield
    except Exception as exc:
        for handler in handlers:
            if not handler.predicate(exc):
                continue

            if handler.on_exception is not None:
                try:
                    handler.on_exception(exc)
                except Exception as callback_exc:
                    if warn_callback_failure is not None:
                        warn_callback_failure("on_exception", callback_exc)
                    else:
                        warn_close_failure(callback_exc)

            _close_resource_sync(
                resource=resource,
                close_on_error=close_on_error,
                close_resource=close_resource,
                warn_close_failure=warn_close_failure,
            )
            raise _mark_handled_exception(handler.map_exception(exc)) from exc

        _close_resource_sync(
            resource=resource,
            close_on_error=close_on_error,
            close_resource=close_resource,
            warn_close_failure=warn_close_failure,
        )
        raise


@asynccontextmanager
async def async_safe_context_template(
    *,
    resource: Optional[R],
    close_on_error: bool,
    close_resource: CloseResourceAsync[R],
    warn_close_failure: Callable[[Exception], None],
    warn_callback_failure: Optional[WarnCallbackFailure] = None,
    handlers: Sequence[SafeContextHandler[R]],
) -> AsyncGenerator[None, None]:
    """执行异步 safe context 骨架。"""

    try:
        yield
    except Exception as exc:
        for handler in handlers:
            if not handler.predicate(exc):
                continue

            if handler.on_exception is not None:
                try:
                    handler.on_exception(exc)
                except Exception as callback_exc:
                    if warn_callback_failure is not None:
                        warn_callback_failure("on_exception", callback_exc)
                    else:
                        warn_close_failure(callback_exc)

            await _close_resource_async(
                resource=resource,
                close_on_error=close_on_error,
                close_resource=close_resource,
                warn_close_failure=warn_close_failure,
            )
            raise _mark_handled_exception(handler.map_exception(exc)) from exc

        await _close_resource_async(
            resource=resource,
            close_on_error=close_on_error,
            close_resource=close_resource,
            warn_close_failure=warn_close_failure,
        )
        raise


__all__ = [
    "SafeContextHandler",
    "async_safe_context_template",
    "execute_retry_async",
    "execute_retry_sync",
    "is_runtime_template_handled_exception",
    "safe_context_template",
]
