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
from typing import Any

from core.logging import get_biz_logger
from settings.runtime import get_settings, has_explicit_settings
from settings.runtime_binding import get_settings_optional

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

    CONNECT_TIMEOUT = "connect_timeout"  # 连接超时（秒）
    BUSY_TIMEOUT = "busy_timeout"  # SQLite busy timeout（毫秒）
    RETRY_COUNT = "retry_count"  # 重试次数
    WAL_MODE = "wal_mode"  # 是否启用 WAL 模式
    CHECK_SAME_THREAD = "check_same_thread"  # SQLite check_same_thread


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


def _raw_config_override(env_key: str, *, include_dotenv: bool = True) -> tuple[bool, str | None]:
    """Return raw override using ENV > .env precedence."""

    try:
        if env_key in os.environ:
            return True, os.environ.get(env_key)
    except Exception:
        return False, None

    if include_dotenv:
        try:
            from core.runtime_env import get_env_path
            from core.storage.fs import load_env_file

            dotenv_values = load_env_file(get_env_path())
            if env_key in dotenv_values:
                return True, dotenv_values.get(env_key)
        except Exception:
            return False, None

    return False, None


def _parse_int_override(env_key: str, raw: str | None, default: Any) -> int:
    raw_text = str(raw if raw is not None else "")
    value = raw_text.strip()
    try:
        if value == "":
            raise ValueError("empty value")
        parsed = int(value)
        if parsed < 0:
            raise ValueError("must be non-negative")
        return parsed
    except Exception as exc:
        biz.warn_once(
            "⚠️ 读取数据库配置失败（回退到默认值）。建议：请检查环境变量值是否符合字段类型；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            环境变量=env_key,
            无效值=raw_text,
            解析错误=str(exc),
            回退值=default,
            exc=exc,
        )
        return int(default)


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
    default = _DB_DEFAULTS.get(key)

    injected_settings = get_settings_optional()
    include_raw_sources = injected_settings is None and not has_explicit_settings()

    if key in _INT_KEYS:
        if include_raw_sources:
            has_raw_override, raw_override = _raw_config_override(env_key, include_dotenv=True)
            if has_raw_override:
                return _parse_int_override(env_key, raw_override, default)

    # Preserve legacy semantics for bool keys, especially for empty-string env
    # values (treated as False). pydantic-settings uses env_ignore_empty=True,
    # which would otherwise ignore "" and keep defaults.
    if key in _BOOL_KEYS:
        has_raw_override, raw = _raw_config_override(env_key, include_dotenv=True) if include_raw_sources else (False, "")

        if has_raw_override:
            s = str(raw)
            if s.strip() == "":
                return False
            return _parse_bool(s)
    try:
        s = get_settings().unwrap()
        v = getattr(s, env_key)
        # Ensure legacy type normalization
        if key in _INT_KEYS:
            return int(v)
        if key in _BOOL_KEYS:
            return bool(v)
        return v
    except Exception as e:
        biz.warn_once(
            "⚠️ 读取数据库配置失败（回退到默认值）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", 环境变量=env_key, exc=e
        )
        return default


__all__ = [
    "DBConfig",
    "get_db_config",
]
