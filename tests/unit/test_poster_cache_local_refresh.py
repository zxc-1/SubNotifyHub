from __future__ import annotations

import asyncio
import os
import time

from core.cache.poster_cache import PosterCache, PosterCacheConfig


def test_cache_local_file_refreshes_cached_bytes_when_source_file_changes(tmp_path):
    cache_dir = tmp_path / "cache"
    src = tmp_path / "poster.jpg"
    src.write_bytes(b"old-bytes")
    now = int(time.time())
    os.utime(src, (now, now))

    poster_cache = PosterCache(
        cache_dir,
        PosterCacheConfig(
            max_age_days=999999,
            max_total_mb=999999,
            max_files=999999,
            max_single_mb=25,
        ),
    )

    first_url = poster_cache.cache_local_file(str(src))
    assert first_url is not None
    cached = next(cache_dir.glob("*.jpg"))
    assert cached.read_bytes() == b"old-bytes"

    src.write_bytes(b"new-bytes")
    os.utime(src, (now + 10, now + 10))

    second_url = poster_cache.cache_local_file(str(src))

    assert second_url is not None
    assert second_url != first_url
    assert cached.read_bytes() == b"new-bytes"


def test_poster_cache_mount_path_trims_env_value(tmp_path, monkeypatch):
    monkeypatch.setenv("POSTER_CACHE_MOUNT_PATH", "  /covers/  ")

    poster_cache = PosterCache(tmp_path)

    assert poster_cache._build_url("demo.jpg") == "/covers/demo.jpg"


def test_blank_poster_cache_ua_falls_back_to_hotlist_ua(tmp_path, monkeypatch):
    from core.cache import poster_cache as poster_cache_module

    captured_headers: dict[str, str] = {}

    async def fake_get_http_client():
        return object()

    async def fake_download_image_bytes(**kwargs):
        captured_headers.update(kwargs["headers"])
        return None

    monkeypatch.setenv("POSTER_CACHE_UA", "   ")
    monkeypatch.setenv("HOTLIST_UA", "hotlist-agent")
    monkeypatch.setattr(poster_cache_module, "get_http_client", fake_get_http_client)
    monkeypatch.setattr(poster_cache_module, "_download_image_bytes", fake_download_image_bytes)

    poster_cache = PosterCache(tmp_path)
    asyncio.run(poster_cache.cache_remote_url("https://example.test/poster.jpg"))

    assert captured_headers["User-Agent"] == "hotlist-agent"
