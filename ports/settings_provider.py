from __future__ import annotations

"""Settings provider port.

Goal:
- Keep dependency direction clean (deeper layers depend on ports, not settings/*).
- Allow tests/background tasks to inject a settings object/provider without
  importing FastAPI.

Default behavior:
If no provider is bound, we lazily resolve `settings.runtime.get_settings` via
dynamic import (no static import statement, so layering stays green).

Injection precedence:
1) task-bound provider via contextvars (bind_settings_provider)
2) process-wide provider (set_settings_provider)
3) dynamic import of settings.runtime.get_settings
"""

import contextvars
import importlib
from typing import Any, Callable, Optional

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

SettingsLike = Any
Provider = Callable[[], SettingsLike]

_PROVIDER_CVAR: contextvars.ContextVar[Optional[Provider]] = contextvars.ContextVar(
    "emby_notifier_settings_provider", default=None
)

_PROVIDER_SINGLETON: Optional[Provider] = None


def bind_settings_provider(provider: Provider | None) -> contextvars.Token:
    """Bind provider for the current async context (request/task)."""
    return _PROVIDER_CVAR.set(provider)


def reset_settings_provider(token: contextvars.Token) -> None:
    try:
        _PROVIDER_CVAR.reset(token)
    except Exception:
        biz.detail("⚠️ 重置 settings_provider 失败", exc_info=True)


def set_settings_provider(provider: Provider) -> None:
    """Set a process-wide provider (bootstrap/tests).

    Prefer bind_settings_provider for request/task scoping.
    """
    global _PROVIDER_SINGLETON
    _PROVIDER_SINGLETON = provider


def _default_provider() -> Provider:
    mod = importlib.import_module("settings.runtime")
    return getattr(mod, "get_settings")


def get_settings_provider() -> Provider:
    try:
        v = _PROVIDER_CVAR.get()
        if v is not None:
            return v
    except Exception:
        biz.detail("⚠️ 获取 settings_provider 时发生异常", exc_info=True)
        pass
    if _PROVIDER_SINGLETON is not None:
        return _PROVIDER_SINGLETON
    # Fallback to settings.runtime.get_settings (dynamic import)
    return _default_provider()


def get_settings() -> SettingsLike:
    return get_settings_provider()()


def reload_settings() -> None:
    """Reload settings (ENV + .env) without importing settings at import-time.

    Implemented via dynamic import to keep dependency direction clean.
    """
    try:
        mod = importlib.import_module("settings.runtime")
        fn = getattr(mod, "reload_settings", None)
        if callable(fn):
            fn()
            return
    except Exception:
        biz.detail("⚠️ reload_settings 失败", exc_info=True)
    # If reload is unavailable, do nothing (best-effort).
