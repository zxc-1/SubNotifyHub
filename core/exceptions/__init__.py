"""Exceptions submodule - unified exception handling.

This module consolidates exception-related functionality:
- Base exceptions (exceptions.py → base.py)
- Exception mapping (exception_mapping.py → mapping.py)
- Exception metrics (exception_metrics.py → metrics.py)
- Safe call decorator (safe_call.py)
- Safe context manager (safe_context.py)
- Recovery strategies (recovery.py)
- Database exception handler (db_exception_handler.py → db_handler.py)

Migration Guide:
    Old import path                      → New import path
    ─────────────────────────────────────────────────────────────
    from core.exceptions import ...      → from core.exceptions import ...
    from core.exception_mapping import ...  → from core.exceptions import ...
    from core.exception_metrics import ...  → from core.exceptions import ...
    from core.safe_call import ...       → from core.exceptions import ...
    from core.safe_context import ...    → from core.exceptions import ...
    from core.recovery import ...        → from core.exceptions import ...
    from core.db_exception_handler import ...  → from core.exceptions import ...
"""

from core.exceptions.base import (
    AppException,
    ConfigurationError,
    DatabaseError,
    DegradedContext,
    ExternalServiceError,
    NetworkError,
    ValidationError,
)
from core.exceptions.db_handler import (
    NON_RETRYABLE_DB_EXCEPTIONS,
    RETRYABLE_DB_EXCEPTIONS,
    DatabaseRetryStrategy,
    async_db_safe_context,
    db_safe_context,
    is_integrity_error,
    is_retryable_db_exception,
    with_db_retry,
)
from core.exceptions.mapping import (
    EXCEPTION_MAPPING,
    get_exception_category,
    map_exception,
)
from core.exceptions.metrics import (
    EXCEPTION_THRESHOLD,
    ExceptionMetrics,
    exception_metrics,
    get_exception_counts,
    get_exception_summary,
    record_exception,
)
from core.exceptions.recovery import (
    CircuitBreaker,
    CircuitBreakerOpenError,
    CircuitState,
    RetryStrategy,
    build_degraded_context,
    with_retry,
)
from core.exceptions.safe_call import (
    _generate_error_id,
    _get_function_info,
    safe_call,
)
from core.exceptions.safe_context import (
    ErrorContext,
    SafeContextResult,
    _build_error_context,
    async_safe_context,
    safe_context,
)

__all__ = [
    # base
    "AppException",
    "NetworkError",
    "DatabaseError",
    "ValidationError",
    "ConfigurationError",
    "ExternalServiceError",
    "DegradedContext",
    # mapping
    "EXCEPTION_MAPPING",
    "map_exception",
    "get_exception_category",
    # metrics
    "ExceptionMetrics",
    "exception_metrics",
    "record_exception",
    "get_exception_counts",
    "get_exception_summary",
    "EXCEPTION_THRESHOLD",
    # safe_call
    "safe_call",
    "_generate_error_id",
    "_get_function_info",
    # safe_context
    "ErrorContext",
    "SafeContextResult",
    "safe_context",
    "async_safe_context",
    "_build_error_context",
    # recovery
    "CircuitState",
    "RetryStrategy",
    "CircuitBreaker",
    "CircuitBreakerOpenError",
    "build_degraded_context",
    "with_retry",
    # db_handler
    "RETRYABLE_DB_EXCEPTIONS",
    "NON_RETRYABLE_DB_EXCEPTIONS",
    "is_retryable_db_exception",
    "is_integrity_error",
    "DatabaseRetryStrategy",
    "with_db_retry",
    "db_safe_context",
    "async_db_safe_context",
]
