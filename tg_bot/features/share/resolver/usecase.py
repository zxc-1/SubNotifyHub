"""Compatibility shim.

Share resolver implementation lives in :mod:`application.usecases.share_resolver`.

This module remains to preserve historic TG-bot import paths.
"""

from __future__ import annotations

from importlib import import_module
from types import ModuleType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    __all__: list[str] = []


def _impl_module() -> ModuleType:
    return import_module("application.usecases.share_resolver.usecase")


def _impl_exports() -> list[str]:
    impl = _impl_module()
    explicit_all = getattr(impl, "__all__", None)
    if explicit_all is not None:
        return [str(name) for name in explicit_all if str(name)]
    return [name for name in dir(impl) if not name.startswith("__")]


if not TYPE_CHECKING:
    __all__ = _impl_exports()


def __getattr__(name: str):
    impl = _impl_module()
    if hasattr(impl, name):
        return getattr(impl, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_impl_exports()))
