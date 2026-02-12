"""Database configurations - centralized database settings.

This module provides unified database configuration for the entire application.
All database values can be overridden via environment variables.

Environment variable format: DB_{KEY_NAME}
Example: DB_BUSY_TIMEOUT=10000

Usage:
    from settings.database import DBConfig, get_db_config
    
    # Get connect timeout
    timeout = get_db_config(DBConfig.CONNECT_TIMEOUT)  # 30
    
    # Get busy timeout (milliseconds)
    busy_ms = get_db_config(DBConfig.BUSY_TIMEOUT)  # 5000
    
    # Get WAL mode setting
    wal_mode = get_db_config(DBConfig.WAL_MODE)  # True
"""

from __future__ import annotations

import os
from enum import Enum
from typing import Any, Union

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


class DBConfig(str, Enum):
    """Database configuration keys.
    
    Keys represent different database settings:
    - CONNECT_TIMEOUT: Connection timeout in seconds
    - BUSY_TIMEOUT: SQLite busy timeout in milliseconds
    - RETRY_COUNT: Number of retry attempts for database operations
    - WAL_MODE: Whether to enable WAL mode for SQLite
    - CHECK_SAME_THREAD: SQLite check_same_thread setting
    """
    
    CONNECT_TIMEOUT = "connect_timeout"       # 连接超时（秒）
    BUSY_TIMEOUT = "busy_timeout"             # SQLite busy timeout（毫秒）
    RETRY_COUNT = "retry_count"               # 重试次数
    WAL_MODE = "wal_mode"                     # 是否启用 WAL 模式
    CHECK_SAME_THREAD = "check_same_thread"   # SQLite check_same_thread


# Default values (matching original hardcoded values in codebase)
_DB_DEFAULTS: dict[DBConfig, Any] = {
    DBConfig.CONNECT_TIMEOUT: 30,
    DBConfig.BUSY_TIMEOUT: 5000,  # milliseconds
    DBConfig.RETRY_COUNT: 3,
    DBConfig.WAL_MODE: True,
    DBConfig.CHECK_SAME_THREAD: False,
}

# Keys that expect integer values
_INT_KEYS = {DBConfig.CONNECT_TIMEOUT, DBConfig.BUSY_TIMEOUT, DBConfig.RETRY_COUNT}

# Keys that expect boolean values
_BOOL_KEYS = {DBConfig.WAL_MODE, DBConfig.CHECK_SAME_THREAD}


def _parse_bool(value: str) -> bool:
    """Parse a string value as boolean.
    
    Args:
        value: String value to parse.
    
    Returns:
        True if value is truthy, False otherwise.
    """
    return value.lower() in ("1", "true", "yes", "on")


def get_db_config(key: DBConfig) -> Any:
    """Get database configuration value.
    
    Checks environment variable first, then falls back to default.
    
    Args:
        key: The configuration key to retrieve.
    
    Returns:
        The configuration value with appropriate type.
    
    Environment Variables:
        DB_{KEY_NAME}: Override value for specific key.
        Example: DB_BUSY_TIMEOUT=10000
    
    Examples:
        >>> get_db_config(DBConfig.CONNECT_TIMEOUT)
        30
        >>> get_db_config(DBConfig.WAL_MODE)
        True
    """
    env_key = f"DB_{key.value.upper()}"
    env_val = os.environ.get(env_key)
    default = _DB_DEFAULTS.get(key)
    
    if env_val is None:
        return default
    
    # Type-specific parsing for integer keys
    if key in _INT_KEYS:
        try:
            val = int(env_val)
            if val >= 0:
                return val
            biz.warning(
                "⚠️ 数据库配置无效（必须非负），使用默认值",
                环境变量=env_key,
                无效值=env_val,
            )
        except ValueError:
            biz.warning(
                "⚠️ 数据库配置无效（非整数），使用默认值",
                环境变量=env_key,
                无效值=env_val,
            )
        return default
    
    # Type-specific parsing for boolean keys
    if key in _BOOL_KEYS:
        return _parse_bool(env_val)
    
    # Return string value for any other keys
    return env_val


__all__ = [
    "DBConfig",
    "get_db_config",
]
