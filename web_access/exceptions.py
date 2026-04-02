class PolicyNotFoundError(KeyError):
    """Raised when a policy/profile cannot be found."""


class ExecutorFailedError(RuntimeError):
    """Raised when an executor fails to load the page."""


class FallbackExhaustedError(RuntimeError):
    """Raised when all fallback modes are exhausted."""


class SessionUnavailableError(RuntimeError):
    """Raised when a session cannot be initialized."""
