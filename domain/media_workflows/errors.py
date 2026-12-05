"""Business errors raised by native media workflows."""

from domain.errors import DomainError


class MediaWorkflowError(DomainError):
    def __init__(self, code: str, message: str, *, retryable: bool = False, details: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = details
