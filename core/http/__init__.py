"""HTTP submodule - unified HTTP client infrastructure.

This module provides a unified interface for HTTP operations, including:
- HTTP client management: get_http_client, create_http_client, close_http_client
- Retry utilities: async_request_with_retry, async_request_with_retry_json
- Exception handling: is_retryable_http_exception, HttpRetryStrategy, with_http_retry

Usage:
    from core.http import get_http_client, async_request_with_retry
    from core.http import is_retryable_http_exception, HttpRetryStrategy
    from core.http import http_safe_context, async_http_safe_context
"""

from __future__ import annotations

from importlib import import_module

__all__ = [
    # clients
    "get_http_client",
    "create_http_client",
    "close_http_client",
    # retry
    "async_request_with_retry",
    "async_request_with_retry_json",
    "async_request_with_retry_text",
    "async_request_with_retry_bytes",
    # exception_handler - type checking
    "is_retryable_http_exception",
    "is_client_error",
    "is_server_error",
    "is_timeout_error",
    "is_connection_error",
    # exception_handler - exception tuples
    "RETRYABLE_HTTP_EXCEPTIONS",
    "NON_RETRYABLE_HTTP_EXCEPTIONS",
    # exception_handler - retry strategy
    "HttpRetryStrategy",
    "with_http_retry",
    # exception_handler - context managers
    "http_safe_context",
    "async_http_safe_context",
]

_EXPORT_MAP = {
    "get_http_client": ".clients",
    "create_http_client": ".clients",
    "close_http_client": ".clients",
    "async_request_with_retry": ".retry",
    "async_request_with_retry_json": ".retry",
    "async_request_with_retry_text": ".retry",
    "async_request_with_retry_bytes": ".retry",
    "is_retryable_http_exception": ".exception_handler",
    "is_client_error": ".exception_handler",
    "is_server_error": ".exception_handler",
    "is_timeout_error": ".exception_handler",
    "is_connection_error": ".exception_handler",
    "RETRYABLE_HTTP_EXCEPTIONS": ".exception_handler",
    "NON_RETRYABLE_HTTP_EXCEPTIONS": ".exception_handler",
    "HttpRetryStrategy": ".exception_handler",
    "with_http_retry": ".exception_handler",
    "http_safe_context": ".exception_handler",
    "async_http_safe_context": ".exception_handler",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
