from __future__ import annotations

"""Runtime settings access.

This module provides:
- context-local Settings binding (contextvars) for request/task scoped overrides
- a global Settings singleton for convenience/backward-compat
- hot reload support without partial, per-field mutation

Why not mutate fields on reload?
-------------------------------
Pydantic Settings may enable validate_assignment, and per-field setattr() can fail mid-way,
leaving the singleton in a mixed/half-updated state. That is extremely hard to debug.

We instead keep a stable proxy object, and atomically swap its backing Settings instance.
"""

import contextvars
import logging
from core.logging import get_biz_logger
import threading
from functools import lru_cache
from typing import Optional

from .all import Settings

biz = get_biz_logger(__name__)


class SettingsProxy:
    """A stable reference that delegates attribute access to a current Settings instance."""

    __slots__ = ("_current",)

    def __init__(self, current: Settings) -> None:
        object.__setattr__(self, "_current", current)

    def swap(self, new_settings: Settings) -> None:
        object.__setattr__(self, "_current", new_settings)

    def unwrap(self) -> Settings:
        return object.__getattribute__(self, "_current")

    def __getattr__(self, name: str):
        return getattr(self.unwrap(), name)

    def __setattr__(self, name: str, value):
        setattr(self.unwrap(), name, value)

    def __repr__(self) -> str:
        try:
            v = getattr(self.unwrap(), "APP_VERSION", None)
        except Exception:
            biz.detail("获取 APP_VERSION 失败", exc_info=True)
            v = None
        return f"<SettingsProxy version={v!r}>"



_SETTINGS_CVAR: contextvars.ContextVar[Optional[object]] = contextvars.ContextVar(
    "emby_notifier_settings", default=None
)


def bind_settings(settings: Settings | SettingsProxy | None) -> contextvars.Token:
    """Bind Settings for the current async context (request/task)."""
    return _SETTINGS_CVAR.set(settings)


def reset_settings(token: contextvars.Token) -> None:
    try:
        _SETTINGS_CVAR.reset(token)
    except Exception:
        biz.detail("settings: 重置失败", exc_info=True)


def get_settings_optional() -> Optional[Settings | SettingsProxy]:
    try:
        v = _SETTINGS_CVAR.get()
        return v  # type: ignore[return-value]
    except Exception:
        biz.detail("获取 settings 失败", exc_info=True)
        return None


_SETTINGS_LOCK = threading.Lock()
_SETTINGS_SINGLETON: Optional[SettingsProxy] = None


@lru_cache()
def _load_settings() -> Settings:
    """Build and validate Settings."""
    s = Settings()
    s.validate_required()
    return s


def set_settings(settings: Settings | SettingsProxy | None) -> None:
    """Explicitly set (or clear) the global Settings singleton."""

    global _SETTINGS_SINGLETON
    with _SETTINGS_LOCK:
        _load_settings.cache_clear()
        if settings is None:
            _SETTINGS_SINGLETON = None
            return
        if isinstance(settings, SettingsProxy):
            _SETTINGS_SINGLETON = settings
        else:
            _SETTINGS_SINGLETON = SettingsProxy(settings)


def get_settings() -> SettingsProxy:
    """Get the Settings singleton (proxy).

    Precedence (scheme A): injected (contextvar) > global singleton > lazy load.
    """

    # Prefer injected settings bound to this async context (e.g. per-request).
    try:
        injected = _SETTINGS_CVAR.get()
        if injected is not None:
            return injected  # type: ignore[return-value]
    except Exception:
        biz.detail("获取注入的 settings 失败", exc_info=True)
        pass

    global _SETTINGS_SINGLETON
    with _SETTINGS_LOCK:
        if _SETTINGS_SINGLETON is None:
            _SETTINGS_SINGLETON = SettingsProxy(_load_settings())
        return _SETTINGS_SINGLETON


def reload_settings() -> None:
    """Reload Settings from current ENV + .env file.

    Rebuilds Settings and atomically swaps the backing instance inside the proxy.
    This preserves references held by other modules while avoiding partial mutation.
    """

    global _SETTINGS_SINGLETON
    with _SETTINGS_LOCK:
        _load_settings.cache_clear()
        new_settings = _load_settings()

        if _SETTINGS_SINGLETON is None:
            _SETTINGS_SINGLETON = SettingsProxy(new_settings)
            biz.ok("✅ 配置重载完成（新单例）")
            return

        _SETTINGS_SINGLETON.swap(new_settings)
        biz.ok("✅ 配置重载完成")
