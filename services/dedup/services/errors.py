"""Shared service-layer errors for dedup services."""

from __future__ import annotations


class ConfigPersistenceError(RuntimeError):
    """Raised when a config change cannot be persisted."""
