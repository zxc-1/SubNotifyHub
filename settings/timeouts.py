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

from enum import Enum
from typing import Optional

from core.logging import get_biz_logger
from settings.env_sources import has_override
from settings.runtime import get_settings, has_explicit_settings
from settings.runtime_binding import get_settings_optional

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
    HTTP_DEFAULT = "http_default"  # 默认 HTTP 超时
    HTTP_SHORT = "http_short"  # 短超时（快速失败）
    HTTP_LONG = "http_long"  # 长超时（大文件、慢接口）

    # Database timeouts
    DB_CONNECT = "db_connect"  # 数据库连接超时
    DB_BUSY = "db_busy"  # SQLite busy timeout (seconds)

    # Task timeouts
    TASK_DEFAULT = "task_default"  # 默认任务超时
    TASK_LONG = "task_long"  # 长任务超时
    TASK_SHORT = "task_short"  # 短任务超时

    # External service timeouts
    TG_API = "tg_api"  # Telegram API 超时
    TMDB_API = "tmdb_api"  # TMDB API 超时
    CLOUD115_API = "cloud115_api"  # 115 API 超时
    MH_API = "mh_api"  # MediaHelp API 超时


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

    # If the caller provides a custom default, it only applies when there is no
    # override in injected Settings/ENV/.env.
    if default is not None and get_settings_optional() is None and not has_override(env_key):
        if has_explicit_settings():
            try:
                return float(getattr(get_settings().unwrap(), env_key))
            except Exception as exc:
                biz.detail("超时配置读取失败：显式 settings 中缺少或无法解析配置，继续尝试默认链路。", 环境变量=env_key, exc=exc)
        try:
            configured = float(getattr(get_settings().unwrap(), env_key))
            builtin_default = float(_TIMEOUT_DEFAULTS.get(category, _FALLBACK_TIMEOUT))
            if configured != builtin_default:
                return configured
        except Exception as exc:
            biz.detail("超时配置读取失败：注入 settings 中缺少或无法解析配置，使用调用方默认值。", 环境变量=env_key, exc=exc)
        return float(default)

    try:
        s = get_settings().unwrap()
        v = getattr(s, env_key)
        return float(v)
    except Exception as e:
        biz.warn_once(
            "⚠️ 读取超时配置失败（回退到默认值）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", 环境变量=env_key, exc=e
        )
        return float(_TIMEOUT_DEFAULTS.get(category, _FALLBACK_TIMEOUT))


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
