from __future__ import annotations

import contextvars
from typing import Optional

from core.logging import get_biz_logger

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
        except Exception as e:
            biz.fail("获取 APP_VERSION 失败（将返回 version=None）。建议：请查看 traceback 定位原因并修复后重试；如是升级引入请考虑回滚。", exc=e)
            v = None
        return f"<SettingsProxy version={v!r}>"


_SETTINGS_CVAR: contextvars.ContextVar[Optional[object]] = contextvars.ContextVar("emby_notifier_settings", default=None)


def bind_settings(settings: Settings | SettingsProxy | None) -> contextvars.Token:
    """Bind Settings for the current async context (request/task)."""
    return _SETTINGS_CVAR.set(settings)


def reset_settings(token: contextvars.Token) -> None:
    try:
        _SETTINGS_CVAR.reset(token)
    except Exception:
        biz.warn_once("⚠️ 非关键异常已忽略：重置 settings 绑定失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)


def get_settings_optional() -> Optional[Settings | SettingsProxy]:
    try:
        v = _SETTINGS_CVAR.get()
        return v  # type: ignore[return-value]
    except Exception as e:
        biz.fail("获取注入的 settings 失败（将返回 None）。建议：请查看 traceback 定位原因并修复后重试；如是升级引入请考虑回滚。", exc=e)
        return None


def _get_settings_optional_unchecked() -> Optional[Settings | SettingsProxy]:
    return _SETTINGS_CVAR.get()  # type: ignore[return-value]
