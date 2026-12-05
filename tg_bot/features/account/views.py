"""Account feature: small UI helpers."""

from __future__ import annotations

from importlib import import_module
from types import ModuleType

from application.usecases.subscription_entrypoints import native_selected, native_status

__all__ = ["mediahelp_need_config_or_relogin_msg"]


def _settings_provider_module() -> ModuleType:
    return import_module("ports.settings_provider")


def mediahelp_need_config_or_relogin_msg() -> str:
    s = _settings_provider_module().get_settings()
    if native_selected(s):
        state = native_status()
        return f"⚠️ 原生订阅暂不可用：{state['reason'] or 'CREDENTIAL_UNAVAILABLE'}"
    if not str(getattr(s, "MEDIAHELP_TOKEN", "") or "").strip():
        return "❌ 未配置 MediaHelp TOKEN（从未登录/未写入），请先在 UI 里登录"
    return "⚠️ MediaHelp token 可能已过期/需重登（将尝试 401 自动重登，失败请在 UI 里重新登录）"


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
