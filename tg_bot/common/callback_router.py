from __future__ import annotations

"""Callback router helper.

This keeps dispatcher logic table-driven while preserving existing priority.
"""
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


import inspect
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Iterable, List, Optional, Sequence, Tuple


Handler = Callable[..., Awaitable[Any]]


@dataclass(frozen=True)
class Route:
    """A single callback route.

    match: predicate that receives callback_data string and returns bool.
    handler: async handler, called with (cb) or (cb, ctx) if it accepts ctx.
    name: optional, for logging/debug.
    """

    match: Callable[[str], bool]
    handler: Handler
    name: str = ''


def prefix_route(prefix: str, handler: Handler, *, name: str = '') -> Route:
    p = str(prefix or '')
    return Route(match=lambda data: str(data or '').startswith(p), handler=handler, name=name or p)


async def dispatch_callback(
    cb: dict,
    routes: Sequence[Route],
    *,
    ctx: Any = None,
) -> bool:
    """Dispatch a callback query.

    Returns True if a route matched and handler was invoked.

    Behavior: first match wins (priority = order in routes).
    """

    data = str((cb or {}).get('data') or '')
    for r in routes:
        try:
            if r.match(data):
                await _call_handler(r.handler, cb, ctx=ctx)
                return True
        except Exception:
            # Let dispatcher decide how to handle exceptions; keep router thin.
            raise
    return False


async def _call_handler(fn: Handler, cb: dict, *, ctx: Any = None) -> Any:
    """Call handler with best-effort ctx injection."""
    try:
        sig = inspect.signature(fn)
        if 'ctx' in sig.parameters:
            return await fn(cb, ctx=ctx)
        if 'context' in sig.parameters:
            return await fn(cb, context=ctx)
    except Exception:
        biz.detail(
            "ℹ️ [回调处理器签名检查]失败：无法检查回调处理函数的参数签名。"
            "可能原因：函数对象异常、inspect 模块错误、动态函数定义问题。"
            "影响：将使用默认调用方式，可能无法正确传递上下文参数",
            exc_info=True
        )
        pass
    return await fn(cb)
