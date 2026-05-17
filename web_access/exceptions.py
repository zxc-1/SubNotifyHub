from __future__ import annotations

from typing import Any


class PolicyNotFoundError(KeyError):
    """Raised when a policy/profile cannot be found."""


class ExecutorFailedError(RuntimeError):
    """Raised when an executor fails to load the page."""

    def __init__(self, message: str, *, metadata: dict[str, Any] | None = None, error_code: str | None = None) -> None:
        super().__init__(message)
        self.metadata = dict(metadata or {})
        self.error_code = error_code


class FallbackExhaustedError(RuntimeError):
    """Raised when all fallback modes are exhausted."""


class SessionUnavailableError(RuntimeError):
    """Raised when a session cannot be initialized."""
