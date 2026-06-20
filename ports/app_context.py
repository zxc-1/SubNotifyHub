"""AppContext access port.

This provides a dependency-light way to access the current AppContext from
non-request code paths (background tasks, tests, CLI). It uses contextvars for
task-local binding, with an optional process-wide fallback for backward
compatibility.
"""

from __future__ import annotations

import contextvars
from typing import Optional

from core.logging import get_biz_logger
from ports.contracts import AppContextPort

biz = get_biz_logger(__name__)

_CTX_CVAR: contextvars.ContextVar[Optional[AppContextPort]] = contextvars.ContextVar("emby_notifier_app_context", default=None)

_CTX_SINGLETON: Optional[AppContextPort] = None


def bind_ctx(ctx: AppContextPort | None) -> contextvars.Token:
    """Bind ctx for the current async context (request/task)."""
    return _CTX_CVAR.set(ctx)


def reset_ctx(token: contextvars.Token) -> None:
    try:
        _CTX_CVAR.reset(token)
    except Exception as e:
        biz.warn_once("⚠️ 重置 app_context 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)


def set_ctx(ctx: AppContextPort | None) -> None:
    """Set (or clear) a process-wide ctx fallback (compat)."""
    global _CTX_SINGLETON
    _CTX_SINGLETON = ctx


def clear_ctx(expected: AppContextPort | None = None) -> bool:
    """Clear process-wide ctx fallback if it still matches ``expected``."""

    global _CTX_SINGLETON
    if expected is not None and _CTX_SINGLETON is not expected:
        return False
    _CTX_SINGLETON = None
    return True


def get_ctx_optional() -> Optional[AppContextPort]:
    """Get ctx if available (task-bound preferred)."""
    try:
        v = _CTX_CVAR.get()
        if v is not None:
            return v
    except Exception as e:
        biz.warn_once("⚠️ 获取 app_context 时发生异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        pass
    return _CTX_SINGLETON


def get_ctx() -> AppContextPort:
    ctx = get_ctx_optional()
    if ctx is None:
        raise RuntimeError(
            "AppContext is not available. Ensure bootstrap exposed it via core.state_compat.expose_ctx() "
            "or bind it explicitly with ports.app_context.bind_ctx()."
        )
    return ctx
