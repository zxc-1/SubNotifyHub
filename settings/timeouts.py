"""Timeout configurations - centralized timeout management.

This module provides unified timeout configuration for the entire application.
All timeout values can be overridden via environment variables.

Environment variable format: TIMEOUT_{CATEGORY_NAME}
Example: TIMEOUT_HTTP_DEFAULT=15.0

Usage:
    from settings.timeouts import TimeoutCategory, get_timeout, get_db_busy_timeout_ms
    
    # Get HTTP default timeout
    timeout = get_timeout(TimeoutCategory.HTTP_DEFAULT)
    
    # Get SQLite busy timeout in milliseconds
    busy_ms = get_db_busy_timeout_ms()
"""

from __future__ import annotations

import os
from enum import Enum
from typing import Optional

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


class TimeoutCategory(str, Enum):
    """Timeout categories for different operations.
    
    Categories are organized by operation type:
    - HTTP_*: HTTP request timeouts
    - DB_*: Database operation timeouts
    - TASK_*: Background task timeouts
    - *_API: External service API timeouts
    """
    
    # HTTP timeouts
    HTTP_DEFAULT = "http_default"      # 默认 HTTP 超时
    HTTP_SHORT = "http_short"          # 短超时（快速失败）
    HTTP_LONG = "http_long"            # 长超时（大文件、慢接口）
    
    # Database timeouts
    DB_CONNECT = "db_connect"          # 数据库连接超时
    DB_BUSY = "db_busy"                # SQLite busy timeout (seconds)
    
    # Task timeouts
    TASK_DEFAULT = "task_default"      # 默认任务超时
    TASK_LONG = "task_long"            # 长任务超时
    TASK_SHORT = "task_short"          # 短任务超时
    
    # External service timeouts
    TG_API = "tg_api"                  # Telegram API 超时
    TMDB_API = "tmdb_api"              # TMDB API 超时
    CLOUD115_API = "cloud115_api"      # 115 API 超时
    MH_API = "mh_api"                  # MediaHelp API 超时


# Default values (matching original hardcoded values in codebase)
_TIMEOUT_DEFAULTS: dict[TimeoutCategory, float] = {
    TimeoutCategory.HTTP_DEFAULT: 10.0,
    TimeoutCategory.HTTP_SHORT: 5.0,
    TimeoutCategory.HTTP_LONG: 30.0,
    TimeoutCategory.DB_CONNECT: 30.0,
    TimeoutCategory.DB_BUSY: 5.0,  # seconds (SQLite busy_timeout is in ms)
    TimeoutCategory.TASK_DEFAULT: 30.0,
    TimeoutCategory.TASK_LONG: 120.0,
    TimeoutCategory.TASK_SHORT: 10.0,
    TimeoutCategory.TG_API: 12.0,
    TimeoutCategory.TMDB_API: 8.0,
    TimeoutCategory.CLOUD115_API: 15.0,
    TimeoutCategory.MH_API: 15.0,
}

# Fallback default when category is not found
_FALLBACK_TIMEOUT: float = 10.0


def get_timeout(category: TimeoutCategory, default: Optional[float] = None) -> float:
    """Get timeout value for a category.
    
    Checks environment variable first, then falls back to default.
    
    Args:
        category: The timeout category to retrieve.
        default: Optional custom default value. If not provided, uses
                 the predefined default for the category.
    
    Returns:
        The timeout value in seconds (always positive).
    
    Environment Variables:
        TIMEOUT_{CATEGORY_NAME}: Override timeout for specific category.
        Example: TIMEOUT_HTTP_DEFAULT=15.0
    
    Examples:
        >>> get_timeout(TimeoutCategory.HTTP_DEFAULT)
        10.0
        >>> get_timeout(TimeoutCategory.HTTP_DEFAULT, default=20.0)
        20.0  # if no env override
    """
    env_key = f"TIMEOUT_{category.value.upper()}"
    env_val = os.environ.get(env_key)
    
    if env_val is not None:
        try:
            val = float(env_val)
            # Check for positive, finite value (reject inf, nan, zero, negative)
            if val > 0 and val != float('inf'):
                return val
            biz.warning(
                "⚠️ 超时配置无效（必须为正有限数），使用默认值",
                环境变量=env_key,
                无效值=env_val,
            )
        except ValueError:
            biz.warning(
                "⚠️ 超时配置无效（非数字），使用默认值",
                环境变量=env_key,
                无效值=env_val,
            )
    
    if default is not None:
        return default
    
    return _TIMEOUT_DEFAULTS.get(category, _FALLBACK_TIMEOUT)


def get_db_busy_timeout_ms() -> int:
    """Get SQLite busy timeout in milliseconds.
    
    SQLite's busy_timeout pragma expects milliseconds, but we store
    the configuration in seconds for consistency. This function
    handles the conversion.
    
    Returns:
        The busy timeout in milliseconds.
    
    Examples:
        >>> get_db_busy_timeout_ms()
        5000  # default: 5 seconds = 5000 ms
    """
    return int(get_timeout(TimeoutCategory.DB_BUSY) * 1000)


__all__ = [
    "TimeoutCategory",
    "get_timeout",
    "get_db_busy_timeout_ms",
]
