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

Reload semantics:
- reload_settings(): best-effort，永不抛异常（避免后台任务因配置错误直接崩）
- reload_settings_strict(): strict，配置不合法会抛异常（用于管理后台保存配置时触发回滚）

重要：任何失败都必须写入业务日志（不允许静默吞没）。
"""

from __future__ import annotations

import contextvars
import importlib
from typing import Any, Callable, Optional

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

SettingsLike = Any
Provider = Callable[[], SettingsLike]

_PROVIDER_CVAR: contextvars.ContextVar[Optional[Provider]] = contextvars.ContextVar("emby_notifier_settings_provider", default=None)

_PROVIDER_SINGLETON: Optional[Provider] = None


def bind_settings_provider(provider: Provider | None) -> contextvars.Token:
    """Bind provider for the current async context (request/task)."""
    return _PROVIDER_CVAR.set(provider)


def reset_settings_provider(token: contextvars.Token) -> None:
    try:
        _PROVIDER_CVAR.reset(token)
    except Exception:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 重置 settings_provider 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True
        )


def set_settings_provider(provider: Provider) -> None:
    """Set a process-wide provider (bootstrap/tests).

    Prefer bind_settings_provider for request/task scoping.
    """

    global _PROVIDER_SINGLETON
    _PROVIDER_SINGLETON = provider


def clear_settings_provider(expected: Provider | None = None) -> bool:
    """Clear the process-wide provider if it still matches ``expected``."""

    global _PROVIDER_SINGLETON
    if expected is not None and _PROVIDER_SINGLETON is not expected:
        return False
    _PROVIDER_SINGLETON = None
    return True


def _default_provider() -> Provider:
    mod = importlib.import_module("settings.runtime")
    return mod.get_settings


def get_settings_provider() -> Provider:
    try:
        v = _PROVIDER_CVAR.get()
        if v is not None:
            return v
    except Exception as e:
        biz.warn_once(
            "⚠️ 获取 settings_provider 时发生异常（将使用默认 provider）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e
        )
    if _PROVIDER_SINGLETON is not None:
        return _PROVIDER_SINGLETON
    return _default_provider()


def get_settings() -> SettingsLike:
    return get_settings_provider()()


def reload_settings() -> None:
    """Reload settings (ENV + .env) in best-effort mode.

    - 不抛异常：调用方无需 try/except
    - 若 reload 入口缺失/导入失败，会记录 warning 日志
    """

    try:
        mod = importlib.import_module("settings.runtime")
        fn = getattr(mod, "reload_settings", None)
        if callable(fn):
            fn()
            return
        biz.warn(
            "⚠️ 配置热重载已跳过：未找到 settings.runtime.reload_settings（可能是版本不匹配）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
    except Exception:
        biz.warn(
            "⚠️ 配置热重载失败：无法导入或执行 settings.runtime.reload_settings。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：依赖缺失、模块加载异常、或启动阶段发生了更早的错误。",
            exc_info=True,
        )


def reload_settings_strict() -> None:
    """Reload settings strictly.

    - 配置不合法会抛异常（供管理后台保存配置时回滚）
    - 失败也会记录 fail 日志（便于排查）
    """

    try:
        mod = importlib.import_module("settings.runtime")
        fn = getattr(mod, "reload_settings_strict", None)
        if callable(fn):
            fn()
            return
        raise RuntimeError("settings.runtime.reload_settings_strict not found")
    except Exception:
        biz.fail(
            "❌ 配置严格校验失败：无法完成热重载（新配置不会生效）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议检查最近一次保存的配置项，修复后再保存。",
            exc_info=True,
        )
        raise
