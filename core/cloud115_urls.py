from __future__ import annotations

from urllib.parse import urlparse

from settings.urls import URLCategory, get_url


def cloud115_url(category: URLCategory, path: str = "") -> str:
    base = get_url(category).rstrip("/")
    if not path:
        return base
    return f"{base}/{path.lstrip('/')}"


def cloud115_webapi_url(path: str) -> str:
    return cloud115_url(URLCategory.CLOUD115_WEBAPI, path)


def cloud115_web_url(path: str) -> str:
    return cloud115_url(URLCategory.CLOUD115_WEB, path)


def cloud115_referer() -> str:
    return cloud115_url(URLCategory.CLOUD115_REFERER) + "/"


def cloud115_origin() -> str:
    parsed = urlparse(cloud115_referer())
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return cloud115_url(URLCategory.CLOUD115_REFERER)
