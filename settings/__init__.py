"""Application settings package.

This package exists to avoid cross-layer dependency inversions.

Historically, Settings lived under ``notifier.settings`` which caused modules
in ``core`` and ``api`` to import from the notifier layer.

Canonical locations:
  - :class:`settings.all.Settings`
  - :func:`settings.runtime.get_settings`
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import all as _all
    from . import runtime as _runtime

    Settings = _all.Settings
    bind_settings = _runtime.bind_settings
    get_settings = _runtime.get_settings
    get_settings_optional = _runtime.get_settings_optional
    reload_settings = _runtime.reload_settings
    reset_settings = _runtime.reset_settings
    set_settings = _runtime.set_settings

__all__ = [
    "Settings",
    "bind_settings",
    "get_settings",
    "get_settings_optional",
    "reload_settings",
    "reset_settings",
    "set_settings",
]

_ALL_EXPORTS = {"Settings"}
_RUNTIME_EXPORTS = {
    "bind_settings",
    "get_settings",
    "get_settings_optional",
    "reload_settings",
    "reset_settings",
    "set_settings",
}


def _all_module():
    return import_module(".all", __name__)


def _runtime_module():
    return import_module(".runtime", __name__)


def __getattr__(name: str):
    if name in _ALL_EXPORTS:
        return getattr(_all_module(), name)
    if name in _RUNTIME_EXPORTS:
        return getattr(_runtime_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
