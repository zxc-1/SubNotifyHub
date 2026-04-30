"""Backward-compatible settings core exports.

Domain-specific settings live in dedicated modules and are composed by
``settings.all.Settings``.
"""

from __future__ import annotations

from .core import BaseSettingsCore, StorageSettingsView

__all__ = ["BaseSettingsCore", "StorageSettingsView"]
