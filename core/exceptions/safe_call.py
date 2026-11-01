"""安全调用装饰器模块。

提供统一的异常处理装饰器，支持同步和异步函数。
集成 BizLogger 记录异常，支持可配置的异常类型、默认值和回调函数。

人话版业务日志要求：
- 捕获并降级：⚠️/❌ [操作描述]：[详细说明]。[建议/后续步骤]
- 不允许静默吞没：任何被捕获并返回默认值的异常，都必须在日志里可见。

Requirements: 1.1, 1.3, 1.4, 1.5, 1.6
"""

from __future__ import annotations

import inspect
import uuid
from functools import wraps
from typing import Any, Callable, Optional, Tuple, Type, TypeVar, Union, overload

from core.exceptions.mapping import get_exception_category
from core.log_helper import log_helper
from core.logging import get_biz_logger, get_biz_logger_adapter, get_span_id, get_trace_id

T = TypeVar("T")
F = TypeVar("F", bound=Callable[..., Any])

_logger = get_biz_logger(__name__)
_biz = get_biz_logger_adapter(__name__)


def _generate_error_id() -> str:
    return uuid.uuid4().hex[:8]


def _get_function_info(func: Callable[..., Any]) -> Tuple[str, str]:
    module = getattr(func, "__module__", "unknown")
    name = getattr(func, "__qualname__", getattr(func, "__name__", "unknown"))
    return module, name


@log_helper
def _handle_exception(
    exc: Exception,
    func: Union[Callable[..., Any], str],
    error_id: str,
    log_level: str,
    include_traceback: bool,
    on_error: Optional[Callable[[Exception], None]],
    *,
    default: Any,
) -> None:
    """统一处理异常（并明确告知已返回默认值）。"""

    if callable(func):
        module, func_name = _get_function_info(func)
    else:
        module, func_name = "unknown", str(func)

    category = get_exception_category(exc)
    span_id = get_span_id() or ""
    trace_id = get_trace_id() or ""

    log_kv = {
        "error_id": error_id,
        "module": module,
        "function": func_name,
        "category": category,
        "span_id": span_id,
        "trace_id": trace_id,
        "exc_type": type(exc).__name__,
        "default": repr(default),
    }

    msg = (
        f"安全调用已降级：{module}.{func_name} 捕获 {type(exc).__name__}（{exc}），已返回默认值={default!r}。"
        f"建议：查看 error_id={error_id} 的堆栈并修复上游；如属预期可降低日志级别。"
    )

    level = (log_level or "error").lower()

    if level == "debug":
        # 调试模式允许走 detail（由 BIZ_DETAIL 控制）
        _biz.detail(msg, **log_kv, stage="safe_call")
    elif level == "info":
        _logger.info(msg, **log_kv)
    elif level == "warning":
        _logger.warn(msg, **log_kv)
    elif level == "critical":
        # critical 也用 fail，确保醒目
        _logger.fail(msg, exc=exc if include_traceback else None, **log_kv)
    else:  # error (default)
        _logger.fail(msg, exc=exc if include_traceback else None, **log_kv)

    if on_error is not None:
        try:
            on_error(exc)
        except Exception as callback_exc:
            _biz.warn_once(
                f"错误回调执行失败：on_error 在 {module}.{func_name} 抛出 {type(callback_exc).__name__}（{callback_exc}）。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "建议：检查回调实现，避免在回调里再次抛异常。",
                key=f"safe_call_cb|{module}.{func_name}|{type(callback_exc).__name__}",
                error_id=error_id,
                module=module,
                function=func_name,
                callback="on_error",
                callback_exc_type=type(callback_exc).__name__,
                stage="safe_call_callback",
                exc_info=True,
            )


@overload
def safe_call(func: F) -> F: ...


@overload
def safe_call(
    *,
    catch: Tuple[Type[Exception], ...] = ...,
    default: Any = ...,
    on_error: Optional[Callable[[Exception], None]] = ...,
    log_level: str = ...,
    include_traceback: bool = ...,
) -> Callable[[F], F]: ...


def safe_call(
    func: Optional[F] = None,
    *,
    catch: Tuple[Type[Exception], ...] = (Exception,),
    default: Any = None,
    on_error: Optional[Callable[[Exception], None]] = None,
    log_level: str = "error",
    include_traceback: bool = True,
) -> Union[F, Callable[[F], F]]:
    """安全调用装饰器，统一处理异常。

    当函数抛出指定异常时：
    - 记录一条可见的人话业务日志（说明已降级并返回默认值）
    - （可选）调用 on_error
    - 返回 default
    """

    def decorator(fn: F) -> F:
        if inspect.iscoroutinefunction(fn):

            @wraps(fn)
            @log_helper
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                error_id = _generate_error_id()
                try:
                    return await fn(*args, **kwargs)
                except catch as e:
                    _handle_exception(
                        e,
                        fn,
                        error_id,
                        log_level,
                        include_traceback,
                        on_error,
                        default=default,
                    )
                    return default

            return async_wrapper  # type: ignore[return-value]

        @wraps(fn)
        @log_helper
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            error_id = _generate_error_id()
            try:
                return fn(*args, **kwargs)
            except catch as e:
                _handle_exception(
                    e,
                    fn,
                    error_id,
                    log_level,
                    include_traceback,
                    on_error,
                    default=default,
                )
                return default

        return sync_wrapper  # type: ignore[return-value]

    if func is not None:
        return decorator(func)
    return decorator
