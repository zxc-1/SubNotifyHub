from __future__ import annotations

"""Deprecated legacy Settings module.

This file previously contained a monolithic Settings implementation and many
parsing helpers.

Canonical settings live in:
  - :class:`settings.all.Settings`
  - :func:`settings.runtime.get_settings`

This shim is kept for backward compatibility with external imports.
It intentionally stays small and re-exports the supported public surface.

Planned removal: after a couple of minor releases once downstream users migrate.
"""

import warnings

warnings.warn(
    "settings._legacy_all is deprecated; "
    "use settings.all.Settings and settings.runtime.get_settings instead",
    DeprecationWarning,
    stacklevel=2,
)

from core.storage import load_env_file  # legacy helper
from core.runtime_env import get_env_path  # legacy helper
from core.version import get_version

from settings.all import Settings, StorageSettingsView, TelegramSettingsView
from settings.runtime import (
    bind_settings,
    get_settings,
    get_settings_optional,
    reload_settings,
    reset_settings,
    set_settings,
)

__all__ = [
    "Settings",
    "TelegramSettingsView",
    "StorageSettingsView",
    "get_settings",
    "get_settings_optional",
    "set_settings",
    "bind_settings",
    "reset_settings",
    "reload_settings",
    "get_env_path",
    "load_env_file",
    "get_version",
]
