from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Dict, Type

from core.exceptions.base import ConfigurationError, ValidationError
from core.logging import get_biz_logger

"""Notifier registry.

Goal: make notifier channels pluggable without editing the core pipeline.

This module provides:
- :class:`NotifierRegistry` for injection (tests/plugins/embedders).
- A module-level *default_registry* used by the built-in notifier factory.

Leaf notifiers register themselves in their modules via the module-level
:func:`register` decorator (backed by *default_registry*).
"""


if TYPE_CHECKING:
    from .base import Notifier

biz = get_biz_logger(__name__)


class NotifierRegistry:
    def __init__(self) -> None:
        self._registry: Dict[str, Type[Any]] = {}
        self._deps: Dict[str, Any] = {}

    def set_deps(self, **deps: Any) -> None:
        """Set shared dependencies injected into notifiers.

        Notifiers can receive deps in two ways:
        - Constructor injection: ``__init__(..., deps=...)``
        - Post-construction injection: define ``set_deps(self, deps: dict)``
        """

        for k, v in (deps or {}).items():
            if v is not None:
                self._deps[str(k)] = v

    def register(self, name: str) -> Callable[[Type[Any]], Type[Any]]:
        key = str(name or "").strip().lower()
        if not key:
            raise ValidationError("notifier name is empty")

        def _wrap(cls: Type[Any]) -> Type[Any]:
            prev = self._registry.get(key)
            if prev and prev is not cls:
                biz.warn(
                    "⚠️ 通知器注册表被覆盖：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    名称=key,
                    旧类=str(prev),
                    新类=str(cls),
                )
            self._registry[key] = cls
            return cls

        return _wrap

    def create(self, name: str, settings) -> "Notifier":
        key = str(name or "").strip().lower()
        if not key:
            raise ValidationError("notifier name is empty")
        cls = self._registry.get(key)
        if not cls:
            raise ConfigurationError(f"unknown notifier: {key}")
        inst = None
        # Prefer explicit injection (settings+deps) where supported.
        for ctor in (
            lambda: cls(settings=settings, deps=dict(self._deps)),  # type: ignore[misc]
            lambda: cls(settings=settings),  # type: ignore[misc]
            lambda: cls(settings),  # type: ignore[misc]
            lambda: cls(),  # type: ignore[call-arg]
        ):
            try:
                inst = ctor()
                break
            except TypeError:
                continue
        if inst is None:
            # Should never happen, but keep a loud failure mode.
            inst = cls(settings)  # type: ignore[misc]

        # Post-construction dependency injection (optional).
        try:
            set_deps_fn = getattr(inst, "set_deps", None)
            if callable(set_deps_fn) and self._deps:
                set_deps_fn(dict(self._deps))
        except Exception as e:
            biz.warn_once("⚠️ 通知器依赖注入失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

        try:
            inst._notifier_type = key
        except Exception as e:
            biz.warn_once("⚠️ 设置通知器类型失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            pass
        return inst

    def list_registered(self) -> list[str]:
        return sorted(self._registry.keys())

    def is_registered(self, name: str) -> bool:
        key = str(name or "").strip().lower()
        return bool(key and key in self._registry)


default_registry = NotifierRegistry()


_BUILTINS_IMPORTED = False


def _ensure_builtins_imported() -> None:
    """Import built-in notifier modules exactly once."""
    global _BUILTINS_IMPORTED
    if _BUILTINS_IMPORTED:
        return
    # Importing these modules triggers @register(...) decorators on default_registry.
    # Keep the list small and explicit.
    from . import telegram  # noqa: F401

    _BUILTINS_IMPORTED = True


def register_builtins(registry: NotifierRegistry | None = None) -> None:
    """Register built-in notifier channels.

    - Built-in notifier modules are imported once (to register into default_registry).
    - If a custom registry is provided, built-ins are mirrored into it *every time*
      this function is called, so embedders/tests using multiple registries do not
      depend on call ordering.
    """

    _ensure_builtins_imported()

    if registry is None or registry is default_registry:
        return

    # Mirror built-ins into the provided registry.
    try:
        for k, cls in default_registry._registry.items():  # type: ignore[attr-defined]
            if not registry.is_registered(k):
                registry._registry[k] = cls  # type: ignore[attr-defined]
    except Exception as e:
        biz.warn_once("⚠️ 镜像内置通知器到自定义注册表失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)


# -----------------------------------------------------------------------------
# Backward-compatible module-level helpers
# -----------------------------------------------------------------------------


def register(name: str) -> Callable[[Type[Any]], Type[Any]]:
    return default_registry.register(name)


def create(name: str, settings) -> "Notifier":
    return default_registry.create(name, settings)


def list_registered() -> list[str]:
    return default_registry.list_registered()


def is_registered(name: str) -> bool:
    return default_registry.is_registered(name)
