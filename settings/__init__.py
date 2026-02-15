"""Application settings package.

This package exists to avoid cross-layer dependency inversions.

Historically, Settings lived under ``notifier.settings`` which caused modules
in ``core`` and ``api`` to import from the notifier layer.

Canonical locations:
  - :class:`settings.all.Settings`
  - :func:`settings.runtime.get_settings`
"""

from __future__ import annotations

from .all import Settings as Settings
from .runtime import bind_settings as bind_settings
from .runtime import get_settings as get_settings
from .runtime import get_settings_optional as get_settings_optional
from .runtime import reload_settings as reload_settings
from .runtime import reset_settings as reset_settings
from .runtime import set_settings as set_settings

__all__ = [
    "Settings",
    "bind_settings",
    "get_settings",
    "get_settings_optional",
    "reload_settings",
    "reset_settings",
    "set_settings",
]
