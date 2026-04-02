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

import asyncio
import contextvars
from functools import lru_cache
from typing import Any, Optional

from pydantic import ValidationError as PydanticValidationError

from core.logging import get_biz_logger

from .all import Settings
from .env_sources import invalidate_dotenv_cache

biz = get_biz_logger(__name__)


# ---------------------------------------------------------------------------
# Settings proxy (stable reference)
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Hot reload pub/sub bus
# ---------------------------------------------------------------------------


class SettingsBus:
    """A tiny pub/sub helper for settings hot-reload."""

    __slots__ = ("_version", "_event")

    def __init__(self) -> None:
        self._version = 0
        self._event: Optional[asyncio.Event] = None

    def version(self) -> int:
        return int(self._version)

    def _ensure_event(self) -> Optional[asyncio.Event]:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return None
        if self._event is None:
            self._event = asyncio.Event()
        return self._event

    def publish(self) -> int:
        """Publish an update and return the new version."""

        self._version += 1
        evt = self._ensure_event()
        if evt is None:
            return int(self._version)

        try:
            evt.set()
        finally:
            self._event = asyncio.Event()
        return int(self._version)

    async def wait_for_update(self, since_version: int, *, timeout: Optional[float] = None) -> int:
        """Wait until settings version changes; returns latest version."""

        target = int(since_version)
        while self._version <= target:
            evt = self._ensure_event()
            if evt is None:
                await asyncio.sleep(0.2)
                continue
            if timeout is None:
                await evt.wait()
            else:
                await asyncio.wait_for(evt.wait(), timeout=timeout)
        return int(self._version)


_SETTINGS_SINGLETON: Optional[SettingsProxy] = None
_SETTINGS_BUS = SettingsBus()


# ---------------------------------------------------------------------------
# Safe-mode / last-known-good tracking (for UI/health)
# ---------------------------------------------------------------------------

_SETTINGS_LAST_GOOD: Settings | None = None
_SETTINGS_LOAD_ERRORS: list[str] = []
_SETTINGS_SAFE_MODE: bool = False


def get_settings_load_errors() -> list[str]:
    """Return latest settings load/validation errors (for /health)."""
    return list(_SETTINGS_LOAD_ERRORS)


def in_safe_mode() -> bool:
    """Whether we are currently using last-known-good/rescue settings."""
    return bool(_SETTINGS_SAFE_MODE)


def _clip(s: Any, *, max_len: int = 220) -> str:
    raw = str(s or "")
    raw = raw.replace("\n", "\\n")
    if len(raw) <= max_len:
        return raw
    return raw[: max(0, max_len - 1)] + "…"


def _format_settings_error(e: Exception, *, limit: int = 10) -> list[str]:
    """Convert exceptions into human-friendly error strings."""
    if isinstance(e, PydanticValidationError):
        out: list[str] = []
        try:
            for it in (e.errors() or [])[:limit]:
                loc = ".".join(str(x) for x in (it.get("loc") or []) if x not in ("__root__",))
                msg = str(it.get("msg") or "").strip()
                if loc:
                    out.append(f"{loc}: {msg}")
                else:
                    out.append(msg or str(it))
        except Exception:
            # fall back to repr
            out = [str(e)]
        return out or [str(e)]
    return [f"{type(e).__name__}: {e}"]


def _construct_rescue_settings(*, overrides: dict[str, Any] | None = None) -> Settings:
    """Construct a Settings object filled with defaults, bypassing validation.

    用于“配置完全无法解析”的救援模式，保证进程能启动、UI 可用。
    """

    data: dict[str, Any] = {}
    try:
        for name, f in getattr(Settings, "model_fields", {}).items():  # pydantic v2
            try:
                data[name] = f.get_default(call_default_factory=True)
            except Exception as exc:
                biz.warn_once(
                    "⚠️ 获取 Settings 默认值失败：该字段将跳过并继续构建救援配置。",
                    key=f"runtime:rescue_default:{name}",
                    site="settings.runtime._construct_rescue_settings",
                    field=name,
                    exc=exc,
                )
    except Exception:
        # As a last resort, construct empty (still better than crashloop)
        data = {}

    if overrides:
        data.update(dict(overrides))

    try:
        return Settings.model_construct(**data)
    except Exception as e:
        biz.fail("构建救援 Settings 失败（将返回空 model_construct）。建议：请查看 traceback 定位原因并修复后重试；如是升级引入请考虑回滚。", exc=e)
        return Settings.model_construct()  # type: ignore[call-arg]


def _build_settings_or_raise() -> Settings:
    """Strict build: may raise (used by admin save for rollback)."""
    s = Settings()
    s.validate_required()
    return s


def _build_settings_best_effort() -> Settings:
    """Best-effort build: never raises; returns last-good/rescue on failure."""

    global _SETTINGS_LAST_GOOD, _SETTINGS_LOAD_ERRORS, _SETTINGS_SAFE_MODE

    try:
        s = _build_settings_or_raise()
        _SETTINGS_LAST_GOOD = s
        _SETTINGS_LOAD_ERRORS = []
        _SETTINGS_SAFE_MODE = False
        return s
    except Exception as e:
        errs = _format_settings_error(e)
        _SETTINGS_LOAD_ERRORS = errs
        _SETTINGS_SAFE_MODE = True

        if _SETTINGS_LAST_GOOD is not None:
            biz.warn(
                "⚠️ 配置加载失败：已自动回退到最后一次成功配置（last-known-good），应用不会退出。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "请进入管理后台检查并修复配置项格式（尤其是列表/URL/数字类型）。",
                错误预览=errs[:5],
            )
            return _SETTINGS_LAST_GOOD

        biz.warn(
            "⚠️ 配置加载失败：当前没有可用的历史配置，已进入救援模式（仅保证管理页面可用）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "请尽快通过管理后台修复配置并保存。",
            错误预览=errs[:5],
        )
        return _construct_rescue_settings(overrides={"APP_ROLE": "api", "CONFIG_STRICT": False})


@lru_cache()
def _load_settings() -> Settings:
    """Build Settings (best-effort)."""

    return _build_settings_best_effort()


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
        injected = _SETTINGS_CVAR.get()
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

    if _SETTINGS_SINGLETON is None:
        _SETTINGS_SINGLETON = SettingsProxy(new_settings)
        v = _SETTINGS_BUS.publish()
        biz.ok("✅ 配置加载完成（新单例已生效）", 版本=v, safe_mode=in_safe_mode())
        return

    _SETTINGS_SINGLETON.swap(new_settings)
    v = _SETTINGS_BUS.publish()
    biz.ok("✅ 配置热重载完成，新设置已生效（无需重启）", 版本=v, safe_mode=in_safe_mode())


def reload_settings_strict() -> None:
    """Reload Settings strictly.

    - 配置不合法会抛异常（供管理后台保存配置时做回滚）
    - 不会影响进程存活：异常应由调用方捕获并返回给用户
    """

    global _SETTINGS_SINGLETON, _SETTINGS_LAST_GOOD, _SETTINGS_LOAD_ERRORS, _SETTINGS_SAFE_MODE

    _load_settings.cache_clear()
    invalidate_dotenv_cache()

    try:
        s = _build_settings_or_raise()
    except Exception as e:
        errs = _format_settings_error(e)
        _SETTINGS_LOAD_ERRORS = errs
        _SETTINGS_SAFE_MODE = True
        biz.fail(
            "❌ 配置校验失败：新配置无法生效（请修复后再保存）。"
            "常见原因：列表字段格式错误、数字字段非数字、URL 缺少协议等。"
            "建议：在管理后台重新编辑并保存，让系统自动规范化。",
            错误预览=errs[:8],
            exc_info=True,
        )
        raise

    _SETTINGS_LAST_GOOD = s
    _SETTINGS_LOAD_ERRORS = []
    _SETTINGS_SAFE_MODE = False

    if _SETTINGS_SINGLETON is None:
        _SETTINGS_SINGLETON = SettingsProxy(s)
    else:
        _SETTINGS_SINGLETON.swap(s)

    v = _SETTINGS_BUS.publish()
    biz.ok("✅ 配置热重载完成（严格模式），新设置已生效", 版本=v)


def get_settings_bus() -> SettingsBus:
    """Return the process-wide settings update bus."""

    return _SETTINGS_BUS
