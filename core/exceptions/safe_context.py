"""安全上下文管理器模块。

提供统一的异常处理上下文管理器，支持同步和异步代码块。
集成 BizLogger 记录异常，支持可配置的异常类型、默认值和回调函数。

人话版业务日志要求：
- 捕获并降级：⚠️/❌ [操作描述]：[详细说明]。[建议/后续步骤]
- 不允许静默吞没：任何被捕获并返回默认值的异常，都必须在日志里可见。

Requirements: 1.2
"""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Iterator, Optional, Tuple, Type, TypeVar

from core.exceptions.mapping import get_exception_category
from core.log_helper import log_helper
from core.logging import get_biz_logger, get_biz_logger_adapter, get_span_id, get_trace_id
from core.runtime_env import env_bool

T = TypeVar("T")

_logger = get_biz_logger(__name__)
_biz = get_biz_logger_adapter(__name__)


def _generate_error_id() -> str:
    return uuid.uuid4().hex[:8]


@dataclass
class ErrorContext:
    """异常上下文信息（结构化 KV）。"""

    error_id: str
    module: str
    function: str
    category: str
    message: str
    timestamp: float
    span_id: Optional[str] = None
    trace_id: Optional[str] = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_id": self.error_id,
            "module": self.module,
            "function": self.function,
            "category": self.category,
            "message": self.message,
            "timestamp": self.timestamp,
            "span_id": self.span_id,
            "trace_id": self.trace_id,
            **self.extra,
        }


def _build_error_context(
    exc: Exception,
    context_name: str,
    error_id: str,
    extra: Optional[dict[str, Any]] = None,
) -> ErrorContext:
    return ErrorContext(
        error_id=error_id,
        module=__name__,
        function=context_name,
        category=get_exception_category(exc),
        message=str(exc),
        timestamp=time.time(),
        span_id=get_span_id() or None,
        trace_id=get_trace_id() or None,
        extra=extra or {},
    )


@log_helper
def _handle_context_exception(
    exc: Exception,
    context_name: str,
    error_id: str,
    log_level: str,
    include_traceback: bool,
    on_error: Optional[Callable[[Exception], None]],
    *,
    default: Any,
    strict: bool,
    extra: Optional[dict[str, Any]] = None,
) -> ErrorContext:
    """统一处理上下文管理器中的异常（并明确告知已返回默认值/是否继续抛出）。"""

    error_ctx = _build_error_context(exc, context_name, error_id, extra)

    log_kv: dict[str, Any] = {
        "error_id": error_id,
        "module": error_ctx.module,
        "function": context_name,
        "category": error_ctx.category,
        "span_id": error_ctx.span_id or "",
        "trace_id": error_ctx.trace_id or "",
        "exc_type": type(exc).__name__,
        "default": repr(default),
        "strict": strict,
    }

    if extra:
        log_kv.update(extra)

    suffix = "将继续抛出异常" if strict else f"已返回默认值={default!r}"

    msg = (
        f"安全上下文已降级：{context_name} 捕获 {type(exc).__name__}（{exc}），{suffix}。"
        f"建议：查看 error_id={error_id} 的堆栈并修复上游；如属预期可降低日志级别。"
    )

    level = (log_level or "error").lower()

    if level == "debug":
        _biz.detail(msg, **log_kv, stage="safe_context")
    elif level == "info":
        _logger.info(msg, **log_kv)
    elif level == "warning":
        _logger.warn(msg, **log_kv)
    elif level == "critical":
        _logger.fail(msg, exc=exc if include_traceback else None, **log_kv)
    else:
        _logger.fail(msg, exc=exc if include_traceback else None, **log_kv)

    if on_error is not None:
        try:
            on_error(exc)
        except Exception as callback_exc:
            _biz.warn_once(
                f"错误回调执行失败：on_error 在 {context_name} 抛出 {type(callback_exc).__name__}（{callback_exc}）。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "建议：检查回调实现，避免在回调里再次抛异常。",
                key=f"safe_context_cb|{context_name}|{type(callback_exc).__name__}",
                error_id=error_id,
                function=context_name,
                callback="on_error",
                callback_exc_type=type(callback_exc).__name__,
                stage="safe_context_callback",
                exc_info=True,
            )

    return error_ctx


class SafeContextResult:
    """安全上下文的结果容器。"""

    def __init__(self, default: Any = None) -> None:
        self._default = default
        self._value: Any = default
        self._exception: Optional[Exception] = None
        self._error_context: Optional[ErrorContext] = None

    @property
    def value(self) -> Any:
        return self._value

    @value.setter
    def value(self, val: Any) -> None:
        self._value = val

    @property
    def exception(self) -> Optional[Exception]:
        return self._exception

    @property
    def error_context(self) -> Optional[ErrorContext]:
        return self._error_context

    @property
    def success(self) -> bool:
        return self._exception is None

    def _set_exception(self, exc: Exception, ctx: ErrorContext) -> None:
        self._exception = exc
        self._error_context = ctx
        self._value = self._default


@contextmanager
@log_helper
def safe_context(
    *,
    catch: Tuple[Type[Exception], ...] = (Exception,),
    default: Any = None,
    on_error: Optional[Callable[[Exception], None]] = None,
    context_name: str = "unknown",
    log_level: str = "error",
    include_traceback: bool = True,
    extra: Optional[dict[str, Any]] = None,
) -> Iterator[SafeContextResult]:
    """安全上下文管理器，用于包装代码块。"""

    error_id = _generate_error_id()
    result = SafeContextResult(default=default)
    strict = env_bool("SAFE_CONTEXT_STRICT", False)

    try:
        yield result
    except catch as e:
        error_ctx = _handle_context_exception(
            e,
            context_name,
            error_id,
            log_level,
            include_traceback,
            on_error,
            default=default,
            strict=strict,
            extra=extra,
        )
        result._set_exception(e, error_ctx)
        if strict:
            raise


@asynccontextmanager
@log_helper
async def async_safe_context(
    *,
    catch: Tuple[Type[Exception], ...] = (Exception,),
    default: Any = None,
    on_error: Optional[Callable[[Exception], None]] = None,
    context_name: str = "unknown",
    log_level: str = "error",
    include_traceback: bool = True,
    extra: Optional[dict[str, Any]] = None,
) -> AsyncIterator[SafeContextResult]:
    """异步版本的安全上下文管理器。"""

    error_id = _generate_error_id()
    result = SafeContextResult(default=default)
    strict = env_bool("SAFE_CONTEXT_STRICT", False)

    try:
        yield result
    except catch as e:
        error_ctx = _handle_context_exception(
            e,
            context_name,
            error_id,
            log_level,
            include_traceback,
            on_error,
            default=default,
            strict=strict,
            extra=extra,
        )
        result._set_exception(e, error_ctx)
        if strict:
            raise
