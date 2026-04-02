"""Retry configurations - centralized retry management.

This module provides unified retry configuration for the entire application.
All retry values can be overridden via environment variables.

Environment variable format:
- RETRY_{CATEGORY}_MAX for max retries
- RETRY_{CATEGORY}_BACKOFF_BASE for backoff base

Example: RETRY_HTTP_DEFAULT_MAX=5

Usage:
    from settings.retries import RetryCategory, RetryConfig, get_retry_config

    # Get HTTP default retry config
    config = get_retry_config(RetryCategory.HTTP_DEFAULT)
    print(config.max_retries)  # 3
    print(config.backoff_base)  # 1.0
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Tuple

from core.logging import get_biz_logger
from settings.runtime import get_settings

biz = get_biz_logger(__name__)


class RetryCategory(str, Enum):
    """Retry categories for different operations.

    Categories are organized by operation type:
    - HTTP_*: HTTP request retries
    - DB_*: Database operation retries
    - TG_API: Telegram API retries
    - EXTERNAL_SERVICE: External service retries
    """

    HTTP_DEFAULT = "http_default"  # 默认 HTTP 重试
    HTTP_CRITICAL = "http_critical"  # 关键 HTTP 请求（更多重试）
    DB_DEFAULT = "db_default"  # 数据库操作重试
    TG_API = "tg_api"  # Telegram API 重试
    EXTERNAL_SERVICE = "external"  # 外部服务重试


@dataclass(frozen=True)
class RetryConfig:
    """Retry configuration.

    Attributes:
        max_retries: Maximum number of retry attempts.
        backoff_base: Base value for exponential backoff (seconds).
        backoff_max: Maximum backoff time (seconds).
        backoff: Tuple of (min, max) for compatibility with existing code.
    """

    max_retries: int
    backoff_base: float
    backoff_max: float
    backoff: Tuple[float, float]  # (min, max) for compatibility

    @classmethod
    def create(cls, max_retries: int, backoff_base: float = 1.0, backoff_max: float = 30.0) -> "RetryConfig":
        """Create a RetryConfig with computed backoff tuple.

        Args:
            max_retries: Maximum number of retry attempts.
            backoff_base: Base value for exponential backoff.
            backoff_max: Maximum backoff time.

        Returns:
            A new RetryConfig instance.
        """
        return cls(
            max_retries=max_retries,
            backoff_base=backoff_base,
            backoff_max=backoff_max,
            backoff=(0.0, backoff_base),
        )


# Default values (matching original hardcoded values in codebase)
_RETRY_DEFAULTS: dict[RetryCategory, RetryConfig] = {
    RetryCategory.HTTP_DEFAULT: RetryConfig.create(3, 1.0, 30.0),
    RetryCategory.HTTP_CRITICAL: RetryConfig.create(5, 1.0, 60.0),
    RetryCategory.DB_DEFAULT: RetryConfig.create(3, 0.1, 5.0),
    RetryCategory.TG_API: RetryConfig.create(3, 0.6, 10.0),
    RetryCategory.EXTERNAL_SERVICE: RetryConfig.create(3, 1.0, 30.0),
}

# Fallback default when category is not found
_FALLBACK_RETRY = RetryConfig.create(3, 1.0, 30.0)


def get_retry_config(category: RetryCategory) -> RetryConfig:
    """Get retry configuration for a category.

    Checks environment variables first, then falls back to defaults.

    Args:
        category: The retry category to retrieve.

    Returns:
        The retry configuration for the category.

    Environment Variables:
        RETRY_{CATEGORY}_MAX: Override max retries for specific category.
        RETRY_{CATEGORY}_BACKOFF_BASE: Override backoff base for specific category.
        Example: RETRY_HTTP_DEFAULT_MAX=5

    Examples:
        >>> config = get_retry_config(RetryCategory.HTTP_DEFAULT)
        >>> config.max_retries
        3
        >>> config.backoff_base
        1.0
    """
    base_key = f"RETRY_{category.value.upper()}"
    default = _RETRY_DEFAULTS.get(category, _FALLBACK_RETRY)

    try:
        s = get_settings().unwrap()
        max_retries = int(getattr(s, f"{base_key}_MAX"))
        backoff_base = float(getattr(s, f"{base_key}_BACKOFF_BASE"))
        backoff_max = float(getattr(s, f"{base_key}_BACKOFF_MAX"))
        return RetryConfig.create(max_retries, backoff_base, backoff_max)
    except Exception as e:
        biz.warn_once(
            "⚠️ 读取重试配置失败（回退到默认值）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", 类别=category.value, exc=e
        )
        return default


__all__ = [
    "RetryCategory",
    "RetryConfig",
    "get_retry_config",
]
