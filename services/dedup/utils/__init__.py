"""工具函数层

包含通用工具函数，如导出、速率限制、重试等。
"""

from __future__ import annotations

from importlib import import_module

__all__ = [
    # export
    "ExportHelper",
    "export_to_json",
    "export_to_csv",
    "get_export_helper",
    # rate_limiter
    "RateLimiter",
    "RateLimiterConfig",
    "ConcurrencyLimiter",
    "get_rate_limiter",
    "get_concurrency_limiter",
    # retry
    "RetryHelper",
    "RetryConfig",
    "RetryResult",
    "retry",
    "get_retry_helper",
]

_EXPORT_MAP = {
    "ExportHelper": ".export",
    "export_to_json": ".export",
    "export_to_csv": ".export",
    "get_export_helper": ".export",
    "RateLimiter": ".rate_limiter",
    "RateLimiterConfig": ".rate_limiter",
    "ConcurrencyLimiter": ".rate_limiter",
    "get_rate_limiter": ".rate_limiter",
    "get_concurrency_limiter": ".rate_limiter",
    "RetryHelper": ".retry",
    "RetryConfig": ".retry",
    "RetryResult": ".retry",
    "retry": ".retry",
    "get_retry_helper": ".retry",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
