"""Shared service-layer errors for dedup services."""

from __future__ import annotations


class ConfigPersistenceError(RuntimeError):
    """Raised when a config change cannot be persisted."""


class ScheduleConfigLoadError(RuntimeError):
    """Raised when persisted schedule state cannot be loaded safely."""


class MonitorPersistenceError(RuntimeError):
    """Raised when a monitor state change cannot be persisted."""


class MonitorLogLoadError(RuntimeError):
    """Raised when persisted monitor logs cannot be loaded safely."""


class NotifyPersistenceError(RuntimeError):
    """Raised when a notification config change cannot be persisted."""


class NotifyConfigLoadError(RuntimeError):
    """Raised when a persisted notification config cannot be loaded safely."""


class OperationLogPersistenceError(RuntimeError):
    """Raised when a completed clean mutation cannot be recorded in the operation log."""


class WhitelistPersistenceError(RuntimeError):
    """Raised when whitelist data cannot be loaded or persisted safely."""
