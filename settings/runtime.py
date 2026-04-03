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

Design note (重要)
-----------------
本项目的配置是通过 UI 在线编辑并支持热重载的：
- 配置写错不应导致进程退出（否则 UI 也打不开，用户无法修复）
- reload 必须遵循“先校验再生效；失败不替换；必要时回滚”的原则

因此本模块提供两类 reload：
- reload_settings(): best-effort，永不抛异常（用于运行中/测试/后台任务）
- reload_settings_strict(): strict，配置不合法时抛异常（用于管理后台保存配置时做回滚）

同时会记录最近一次配置加载错误，供 /health 展示。
"""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

from core.logging import get_biz_logger
from settings.runtime_binding import SettingsProxy, bind_settings, get_settings_optional, reset_settings
from settings.runtime_health import get_settings_load_errors, in_safe_mode, set_safe_mode, set_settings_last_good, set_settings_load_errors
from settings.runtime_reload import SettingsBus, get_settings_bus
from settings.runtime_rescue import _format_settings_error, build_settings_best_effort, construct_rescue_settings
from settings.runtime_rescue import build_settings_or_raise as _build_settings_or_raise

from .all import Settings
from .env_sources import invalidate_dotenv_cache

# split-owner contract markers:
# from settings.runtime_binding import SettingsProxy, bind_settings, reset_settings, get_settings_optional
# from settings.runtime_rescue import construct_rescue_settings, build_settings_best_effort

biz = get_biz_logger(__name__)

_RUNTIME_SPLIT_IMPORTS = (
    bind_settings,
    reset_settings,
    get_settings_load_errors,
    SettingsBus,
    construct_rescue_settings,
)


_SETTINGS_SINGLETON: Optional[SettingsProxy] = None


@lru_cache()
def _load_settings() -> Settings:
    """Build Settings (best-effort)."""

    return build_settings_best_effort()


def set_settings(settings: Settings | SettingsProxy | None) -> None:
    """Explicitly set (or clear) the global Settings singleton."""

    global _SETTINGS_SINGLETON
    _load_settings.cache_clear()
    invalidate_dotenv_cache()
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

    try:
        injected = get_settings_optional()
        if injected is not None:
            return injected  # type: ignore[return-value]
    except Exception as e:
        biz.warn_once("获取注入的 settings 失败（将使用全局 settings）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    global _SETTINGS_SINGLETON
    if _SETTINGS_SINGLETON is None:
        _SETTINGS_SINGLETON = SettingsProxy(_load_settings())
        biz.ok("✅ 配置首次加载完成，已生成全局 Settings 单例")
    return _SETTINGS_SINGLETON


def reload_settings() -> None:
    """Reload Settings from current ENV + .env file (best-effort).

    - 永不抛异常：避免因配置错误导致进程 crashloop
    - 若新配置不合法：自动使用 last-known-good 或救援配置
    """

    global _SETTINGS_SINGLETON
    _load_settings.cache_clear()
    invalidate_dotenv_cache()

    new_settings = _load_settings()
    bus = get_settings_bus()

    if _SETTINGS_SINGLETON is None:
        _SETTINGS_SINGLETON = SettingsProxy(new_settings)
        v = bus.publish()
        biz.ok("✅ 配置加载完成（新单例已生效）", 版本=v, safe_mode=in_safe_mode())
        return

    _SETTINGS_SINGLETON.swap(new_settings)
    v = bus.publish()
    biz.ok("✅ 配置热重载完成，新设置已生效（无需重启）", 版本=v, safe_mode=in_safe_mode())


def reload_settings_strict() -> None:
    """Reload Settings strictly.

    - 配置不合法会抛异常（供管理后台保存配置时做回滚）
    - 不会影响进程存活：异常应由调用方捕获并返回给用户
    """

    global _SETTINGS_SINGLETON

    _load_settings.cache_clear()
    invalidate_dotenv_cache()

    try:
        s = _build_settings_or_raise()
    except Exception as e:
        errs = _format_settings_error(e)
        set_settings_load_errors(errs)
        set_safe_mode(True)
        biz.fail(
            "❌ 配置校验失败：新配置无法生效（请修复后再保存）。"
            "常见原因：列表字段格式错误、数字字段非数字、URL 缺少协议等。"
            "建议：在管理后台重新编辑并保存，让系统自动规范化。",
            错误预览=errs[:8],
            exc_info=True,
        )
        raise

    set_settings_last_good(s)
    set_settings_load_errors([])
    set_safe_mode(False)

    if _SETTINGS_SINGLETON is None:
        _SETTINGS_SINGLETON = SettingsProxy(s)
    else:
        _SETTINGS_SINGLETON.swap(s)

    v = get_settings_bus().publish()
    biz.ok("✅ 配置热重载完成（严格模式），新设置已生效", 版本=v)
