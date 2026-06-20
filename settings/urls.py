"""URL configurations - centralized URL management.

This module provides unified URL configuration for external services.
All URL values can be overridden via environment variables.

Environment variable format: URL_{CATEGORY_NAME}
Example: URL_TELEGRAM_API=https://custom.telegram.api

Usage:
    from settings.urls import (
        URLCategory,
        get_url,
        get_telegram_api_url,
        get_tmdb_api_url,
        get_tmdb_image_url,
        get_tmdb_detail_url,
        get_imdb_url,
        get_douban_search_url,
        get_115_share_url,
    )

    # Get base URL
    base = get_url(URLCategory.TELEGRAM_API)

    # Build complete URLs
    tg_url = get_telegram_api_url(token, "sendMessage")
    tmdb_url = get_tmdb_api_url("/movie/123")
"""

from __future__ import annotations

import urllib.parse
from enum import Enum
from typing import Optional

from core.logging import get_biz_logger
from settings.runtime import get_settings

biz = get_biz_logger(__name__)


class URLCategory(str, Enum):
    """URL categories for different external services.

    Categories are organized by service provider:
    - TELEGRAM_*: Telegram API URLs
    - TMDB_*: The Movie Database URLs
    - CLOUD115_*: 115 Cloud service URLs
    - DOUBAN_*: Douban URLs
    - IMDB_*: IMDB URLs
    """

    # Telegram
    TELEGRAM_API = "telegram_api"

    # TMDB (The Movie Database)
    TMDB_API = "tmdb_api"
    TMDB_IMAGE = "tmdb_image"
    TMDB_WEB = "tmdb_web"

    # 115 Cloud
    CLOUD115_WEB = "cloud115_web"
    CLOUD115_WEBAPI = "cloud115_webapi"
    CLOUD115_QRCODE = "cloud115_qrcode"
    CLOUD115_PASSPORT = "cloud115_passport"
    CLOUD115_LIXIAN = "cloud115_lixian"
    CLOUD115_SHARE = "cloud115_share"
    CLOUD115_REFERER = "cloud115_referer"

    # Other services
    DOUBAN_SEARCH = "douban_search"
    IMDB_TITLE = "imdb_title"


# Default URL values
_URL_DEFAULTS: dict[URLCategory, str] = {
    URLCategory.TELEGRAM_API: "https://api.telegram.org",
    URLCategory.TMDB_API: "https://api.themoviedb.org/3",
    URLCategory.TMDB_IMAGE: "https://image.tmdb.org/t/p",
    URLCategory.TMDB_WEB: "https://www.themoviedb.org",
    URLCategory.CLOUD115_WEB: "https://115.com",
    URLCategory.CLOUD115_WEBAPI: "https://webapi.115.com",
    URLCategory.CLOUD115_QRCODE: "https://qrcodeapi.115.com",
    URLCategory.CLOUD115_PASSPORT: "https://passportapi.115.com",
    URLCategory.CLOUD115_LIXIAN: "https://lixian.115.com",
    URLCategory.CLOUD115_SHARE: "https://115.com/s",
    URLCategory.CLOUD115_REFERER: "https://115.com/",
    URLCategory.DOUBAN_SEARCH: "https://www.douban.com/search",
    URLCategory.IMDB_TITLE: "https://www.imdb.com/title",
}


def _is_valid_url(url: str) -> bool:
    """Check if a string is a valid URL.

    Args:
        url: The string to validate.

    Returns:
        True if the string is a valid HTTP/HTTPS URL.
    """
    if not url:
        return False
    try:
        result = urllib.parse.urlparse(url)
        return result.scheme in ("http", "https") and bool(result.netloc)
    except Exception:
        biz.warn_once(
            "⚠️ 已忽略异常并继续执行：_is_valid_url 内部发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
            key="ignored:_is_valid_url",
            site="_is_valid_url",
            exc_info=True,
        )
        return False


def get_url(category: URLCategory) -> str:
    """Get URL for a category.

    Checks environment variable first, then falls back to default.

    Args:
        category: The URL category to retrieve.

    Returns:
        The URL string for the category.

    Environment Variables:
        URL_{CATEGORY_NAME}: Override URL for specific category.
        Example: URL_TELEGRAM_API=https://custom.api

    Examples:
        >>> get_url(URLCategory.TELEGRAM_API)
        'https://api.telegram.org'
    """
    env_key = f"URL_{category.value.upper()}"
    try:
        s = get_settings().unwrap()
        v = getattr(s, env_key)
        return str(v or "").rstrip("/")
    except Exception as e:
        biz.warn_once(
            "⚠️ 读取 URL 配置失败（回退到默认值）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", 环境变量=env_key, exc=e
        )
        return _URL_DEFAULTS.get(category, "").rstrip("/")


def get_telegram_api_url(token: str, method: str) -> str:
    """Build Telegram Bot API URL.

    Args:
        token: The bot token.
        method: The API method name (e.g., "sendMessage", "getUpdates").

    Returns:
        Complete Telegram API URL.

    Examples:
        >>> get_telegram_api_url("123:ABC", "sendMessage")
        'https://api.telegram.org/bot123:ABC/sendMessage'
    """
    base = get_url(URLCategory.TELEGRAM_API)
    return f"{base}/bot{token}/{method}"


def get_tmdb_api_url(path: str) -> str:
    """Build TMDB API URL.

    Args:
        path: The API path (e.g., "/movie/123", "/search/movie").

    Returns:
        Complete TMDB API URL.

    Examples:
        >>> get_tmdb_api_url("/movie/123")
        'https://api.themoviedb.org/3/movie/123'
    """
    base = get_url(URLCategory.TMDB_API)
    # Ensure path starts with /
    if path and not path.startswith("/"):
        path = "/" + path
    return f"{base}{path}"


def get_tmdb_image_url(path: str, size: str = "w500") -> str:
    """Build TMDB image URL.

    Args:
        path: The image path (e.g., "/abc123.jpg").
        size: The image size (e.g., "w500", "original"). Default is "w500".

    Returns:
        Complete TMDB image URL.

    Examples:
        >>> get_tmdb_image_url("/abc123.jpg")
        'https://image.tmdb.org/t/p/w500/abc123.jpg'
        >>> get_tmdb_image_url("/abc123.jpg", "original")
        'https://image.tmdb.org/t/p/original/abc123.jpg'
    """
    base = get_url(URLCategory.TMDB_IMAGE)
    # Ensure path starts with /
    if path and not path.startswith("/"):
        path = "/" + path
    return f"{base}/{size}{path}"


def get_tmdb_detail_url(media_type: str, tmdb_id: int) -> str:
    """Build TMDB detail page URL.

    Args:
        media_type: The media type ("movie", "tv", "episode", "season", "series").
        tmdb_id: The TMDB ID.

    Returns:
        Complete TMDB detail page URL.

    Examples:
        >>> get_tmdb_detail_url("movie", 123)
        'https://www.themoviedb.org/movie/123'
        >>> get_tmdb_detail_url("tv", 456)
        'https://www.themoviedb.org/tv/456'
    """
    base = get_url(URLCategory.TMDB_WEB)
    # Normalize media type
    mt = (media_type or "").lower()
    if mt in ("episode", "season", "series", "tv"):
        path = "tv"
    else:
        path = "movie"
    return f"{base}/{path}/{tmdb_id}"


def get_imdb_url(imdb_id: str) -> str:
    """Build IMDB title URL.

    Args:
        imdb_id: The IMDB ID (e.g., "tt1234567").

    Returns:
        Complete IMDB URL.

    Examples:
        >>> get_imdb_url("tt1234567")
        'https://www.imdb.com/title/tt1234567'
    """
    base = get_url(URLCategory.IMDB_TITLE)
    return f"{base}/{imdb_id}"


def get_douban_search_url(query: str, year: Optional[int] = None) -> str:
    """Build Douban search URL.

    Args:
        query: The search query (title).
        year: Optional year to append to query.

    Returns:
        Complete Douban search URL with URL-encoded query.

    Examples:
        >>> get_douban_search_url("流浪地球")
        'https://www.douban.com/search?q=%E6%B5%81%E6%B5%AA%E5%9C%B0%E7%90%83'
        >>> get_douban_search_url("流浪地球", 2019)
        'https://www.douban.com/search?q=%E6%B5%81%E6%B5%AA%E5%9C%B0%E7%90%83%202019'
    """
    base = get_url(URLCategory.DOUBAN_SEARCH)
    search_query = query
    if year:
        search_query = f"{query} {year}"
    encoded = urllib.parse.quote(search_query)
    return f"{base}?q={encoded}"


def get_115_share_url(share_code: str, password: Optional[str] = None) -> str:
    """Build 115 share URL.

    Args:
        share_code: The share code.
        password: Optional password for the share.

    Returns:
        Complete 115 share URL.

    Examples:
        >>> get_115_share_url("abc123")
        'https://115.com/s/abc123'
        >>> get_115_share_url("abc123", "pwd")
        'https://115.com/s/abc123?password=pwd'
    """
    base = get_url(URLCategory.CLOUD115_SHARE)
    if password:
        return f"{base}/{share_code}?password={password}"
    return f"{base}/{share_code}"


__all__ = [
    "URLCategory",
    "get_url",
    "get_telegram_api_url",
    "get_tmdb_api_url",
    "get_tmdb_image_url",
    "get_tmdb_detail_url",
    "get_imdb_url",
    "get_douban_search_url",
    "get_115_share_url",
]
