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

import os
from dataclasses import dataclass
from enum import Enum
from typing import Tuple

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


class RetryCategory(str, Enum):
    """Retry categories for different operations.
    
    Categories are organized by operation type:
    - HTTP_*: HTTP request retries
    - DB_*: Database operation retries
    - TG_API: Telegram API retries
    - EXTERNAL_SERVICE: External service retries
    """
    
    HTTP_DEFAULT = "http_default"      # 默认 HTTP 重试
    HTTP_CRITICAL = "http_critical"    # 关键 HTTP 请求（更多重试）
    DB_DEFAULT = "db_default"          # 数据库操作重试
    TG_API = "tg_api"                  # Telegram API 重试
    EXTERNAL_SERVICE = "external"      # 外部服务重试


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
    def create(
        cls, 
        max_retries: int, 
        backoff_base: float = 1.0, 
        backoff_max: float = 30.0
    ) -> "RetryConfig":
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
    
    max_retries = default.max_retries
    backoff_base = default.backoff_base
    backoff_max = default.backoff_max
    
    # Check environment overrides for max_retries
    max_env = os.environ.get(f"{base_key}_MAX")
    if max_env:
        try:
            val = int(max_env)
            if val >= 0:
                max_retries = val
            else:
                biz.warning(
                    "⚠️ 重试次数配置无效（必须非负），使用默认值",
                    环境变量=f"{base_key}_MAX",
                    无效值=max_env,
                )
        except ValueError:
            biz.warning(
                "⚠️ 重试次数配置无效（非整数），使用默认值",
                环境变量=f"{base_key}_MAX",
                无效值=max_env,
            )
    
    # Check environment overrides for backoff_base
    base_env = os.environ.get(f"{base_key}_BACKOFF_BASE")
    if base_env:
        try:
            val = float(base_env)
            if val >= 0 and val != float('inf'):
                backoff_base = val
            else:
                biz.warning(
                    "⚠️ 退避基数配置无效（必须非负有限数），使用默认值",
                    环境变量=f"{base_key}_BACKOFF_BASE",
                    无效值=base_env,
                )
        except ValueError:
            biz.warning(
                "⚠️ 退避基数配置无效（非数字），使用默认值",
                环境变量=f"{base_key}_BACKOFF_BASE",
                无效值=base_env,
            )
    
    # Check environment overrides for backoff_max
    max_backoff_env = os.environ.get(f"{base_key}_BACKOFF_MAX")
    if max_backoff_env:
        try:
            val = float(max_backoff_env)
            if val >= 0 and val != float('inf'):
                backoff_max = val
            else:
                biz.warning(
                    "⚠️ 退避上限配置无效（必须非负有限数），使用默认值",
                    环境变量=f"{base_key}_BACKOFF_MAX",
                    无效值=max_backoff_env,
                )
        except ValueError:
            biz.warning(
                "⚠️ 退避上限配置无效（非数字），使用默认值",
                环境变量=f"{base_key}_BACKOFF_MAX",
                无效值=max_backoff_env,
            )
    
    return RetryConfig.create(max_retries, backoff_base, backoff_max)


__all__ = [
    "RetryCategory",
    "RetryConfig",
    "get_retry_config",
]
