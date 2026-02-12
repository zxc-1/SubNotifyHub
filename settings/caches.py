"""Cache configurations - centralized cache management.

This module provides unified cache configuration for the entire application.
All cache values can be overridden via environment variables.

Environment variable format:
- CACHE_TTL_{CATEGORY} for TTL values
- CACHE_SIZE_{CATEGORY} for size values

Example: CACHE_TTL_SHORT=120

Usage:
    from settings.caches import CacheTTL, CacheSize, CacheConfig
    from settings.caches import get_cache_ttl, get_cache_size, get_cache_config
    
    # Get short TTL
    ttl = get_cache_ttl(CacheTTL.SHORT)  # 60 seconds
    
    # Get medium cache size
    size = get_cache_size(CacheSize.MEDIUM)  # 1000 items
    
    # Get combined config
    config = get_cache_config(CacheTTL.MEDIUM, CacheSize.SMALL)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


class CacheTTL(str, Enum):
    """Cache TTL categories.
    
    Categories represent different cache lifetimes:
    - SHORT: Quick expiration for frequently changing data
    - MEDIUM: Moderate expiration for semi-stable data
    - LONG: Extended expiration for stable data
    - PERSISTENT: Very long expiration for rarely changing data
    """
    
    SHORT = "short"           # 短期缓存（1-5 分钟）
    MEDIUM = "medium"         # 中期缓存（5-30 分钟）
    LONG = "long"             # 长期缓存（1-24 小时）
    PERSISTENT = "persistent" # 持久缓存（天级别）


class CacheSize(str, Enum):
    """Cache size categories.
    
    Categories represent different cache capacities:
    - SMALL: Limited capacity for memory-constrained scenarios
    - MEDIUM: Balanced capacity for typical use cases
    - LARGE: Extended capacity for high-volume scenarios
    """
    
    SMALL = "small"    # 小缓存（100-500 条）
    MEDIUM = "medium"  # 中缓存（500-2000 条）
    LARGE = "large"    # 大缓存（2000-10000 条）


@dataclass(frozen=True)
class CacheConfig:
    """Cache configuration combining TTL and size.
    
    Attributes:
        ttl_seconds: Time-to-live in seconds.
        max_size: Maximum number of items in cache.
    """
    
    ttl_seconds: int
    max_size: int


# Default TTL values (seconds)
_TTL_DEFAULTS: dict[CacheTTL, int] = {
    CacheTTL.SHORT: 60,         # 1 minute
    CacheTTL.MEDIUM: 600,       # 10 minutes
    CacheTTL.LONG: 3600,        # 1 hour
    CacheTTL.PERSISTENT: 86400, # 1 day
}

# Default size values
_SIZE_DEFAULTS: dict[CacheSize, int] = {
    CacheSize.SMALL: 200,
    CacheSize.MEDIUM: 1000,
    CacheSize.LARGE: 5000,
}

# Fallback defaults
_FALLBACK_TTL: int = 600
_FALLBACK_SIZE: int = 1000


def get_cache_ttl(category: CacheTTL) -> int:
    """Get cache TTL in seconds.
    
    Args:
        category: The TTL category to retrieve.
    
    Returns:
        The TTL value in seconds (always positive).
    
    Environment Variables:
        CACHE_TTL_{CATEGORY}: Override TTL for specific category.
        Example: CACHE_TTL_SHORT=120
    
    Examples:
        >>> get_cache_ttl(CacheTTL.SHORT)
        60
    """
    env_key = f"CACHE_TTL_{category.value.upper()}"
    env_val = os.environ.get(env_key)
    
    if env_val:
        try:
            val = int(env_val)
            if val > 0:
                return val
            biz.warning(
                "⚠️ 缓存 TTL 配置无效（必须为正数），使用默认值",
                环境变量=env_key,
                无效值=env_val,
            )
        except ValueError:
            biz.warning(
                "⚠️ 缓存 TTL 配置无效（非整数），使用默认值",
                环境变量=env_key,
                无效值=env_val,
            )
    
    return _TTL_DEFAULTS.get(category, _FALLBACK_TTL)


def get_cache_size(category: CacheSize) -> int:
    """Get cache max size.
    
    Args:
        category: The size category to retrieve.
    
    Returns:
        The maximum cache size (always positive).
    
    Environment Variables:
        CACHE_SIZE_{CATEGORY}: Override size for specific category.
        Example: CACHE_SIZE_MEDIUM=2000
    
    Examples:
        >>> get_cache_size(CacheSize.MEDIUM)
        1000
    """
    env_key = f"CACHE_SIZE_{category.value.upper()}"
    env_val = os.environ.get(env_key)
    
    if env_val:
        try:
            val = int(env_val)
            if val > 0:
                return val
            biz.warning(
                "⚠️ 缓存大小配置无效（必须为正数），使用默认值",
                环境变量=env_key,
                无效值=env_val,
            )
        except ValueError:
            biz.warning(
                "⚠️ 缓存大小配置无效（非整数），使用默认值",
                环境变量=env_key,
                无效值=env_val,
            )
    
    return _SIZE_DEFAULTS.get(category, _FALLBACK_SIZE)


def get_cache_config(ttl: CacheTTL, size: CacheSize) -> CacheConfig:
    """Get combined cache configuration.
    
    Args:
        ttl: The TTL category.
        size: The size category.
    
    Returns:
        A CacheConfig with the specified TTL and size.
    
    Examples:
        >>> config = get_cache_config(CacheTTL.MEDIUM, CacheSize.SMALL)
        >>> config.ttl_seconds
        600
        >>> config.max_size
        200
    """
    return CacheConfig(
        ttl_seconds=get_cache_ttl(ttl),
        max_size=get_cache_size(size),
    )


__all__ = [
    "CacheTTL",
    "CacheSize",
    "CacheConfig",
    "get_cache_ttl",
    "get_cache_size",
    "get_cache_config",
]
