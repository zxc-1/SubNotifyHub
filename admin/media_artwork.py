"""Browser URLs for stored TMDB artwork: warmed into poster_cache when possible, otherwise the TMDB image URL itself.

The URL goes out as it is and never passes through the URL-hiding text cleaners; rapid transfer (#314) lost its posters
that way, its fallback URL came back as [REDACTED_URL].
"""

import asyncio
from collections.abc import Iterable

from fastapi import Request

from core.logging import get_biz_logger_adapter
from settings.urls import get_tmdb_image_url

_LOG = get_biz_logger_adapter(__name__)
# (stored TMDB path, URL field in the view, TMDB image size); the development seed warms these same URLs
ARTWORK_IMAGES = (("poster_path", "poster_url", "w500"), ("backdrop_path", "backdrop_url", "w1280"))
_PARALLEL_WARMS = 8


async def _image_url(cache: object, path: object, size: str, gate: asyncio.Semaphore) -> str | None:
    if not isinstance(path, str) or not path:
        return None
    url = get_tmdb_image_url(path, size)
    warm = getattr(cache, "cache_remote_url", None)
    if not callable(warm):
        return url
    async with gate:
        try:
            cached = await warm(url)
        except Exception as exc:  # poster_cache 只是加速：缓存失败时浏览器直接取 TMDB 原图
            _LOG.warn_once("媒体订阅：海报缓存失败，已返回 TMDB 原图地址，不影响展示。", key="media_artwork_cache_failed", exc=exc)
            return url
    return str(cached) if cached else url


async def with_artwork(request: Request, items: Iterable[dict], *, keep_paths: bool = False) -> list[dict]:
    """Each item with poster_url / backdrop_url; its TMDB paths stay only when the API already exposes them (catalog replies)."""
    cache = getattr(request.app.state, "poster_cache", None)
    gate = asyncio.Semaphore(_PARALLEL_WARMS)
    stored_keys = set() if keep_paths else {stored for stored, _, _ in ARTWORK_IMAGES}

    async def one(item: dict) -> dict:
        urls = await asyncio.gather(*(_image_url(cache, item.get(stored), size, gate) for stored, _, size in ARTWORK_IMAGES))
        view = {key: value for key, value in item.items() if key not in stored_keys}
        return {**view, **{field: url for (_, field, _), url in zip(ARTWORK_IMAGES, urls, strict=True)}}

    return list(await asyncio.gather(*(one(item) for item in items)))
