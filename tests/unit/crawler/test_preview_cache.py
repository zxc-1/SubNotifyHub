from __future__ import annotations

import asyncio
import base64
import os
import time
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from crawler import forum_image_mirrors, preview_images
from crawler.preview_cache import fetch_cached_preview

_TINY_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
_URL = "https://imgfor80.me/images/a.jpg"
_REFERER = "https://sht.example/t/1"


@pytest.fixture()
def cache_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))
    monkeypatch.setattr(forum_image_mirrors, "_preferred_hosts", {})
    return tmp_path / "cover_cache"


def _serve(monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    real_client = preview_images._http_client
    monkeypatch.setattr(preview_images, "_http_client", lambda: real_client(transport=httpx.MockTransport(record)))
    return seen


def _fetch(url: str = _URL):
    return asyncio.run(fetch_cached_preview(url, referer=_REFERER))


def _cached_files(root: Path, suffix: str) -> list[Path]:
    return sorted(p for p in (root / "previews").rglob(f"*{suffix}") if p.is_file())


def test_second_request_is_served_from_disk_without_touching_upstream(monkeypatch: pytest.MonkeyPatch, cache_root: Path) -> None:
    seen = _serve(monkeypatch, lambda _r: httpx.Response(200, content=_TINY_PNG))

    first = _fetch()
    second = _fetch()

    assert first is not None and second is not None
    assert (second.data, second.mime) == (_TINY_PNG, "image/png")
    assert len(seen) == 1
    assert len(_cached_files(cache_root, ".img")) == 1


def test_mirror_hit_is_cached_under_the_requested_url(monkeypatch: pytest.MonkeyPatch, cache_root: Path) -> None:  # noqa: ARG001
    url = "https://tu.ymawv.la/tupian/forum/202604/24/abc.jpg"
    seen = _serve(monkeypatch, lambda r: httpx.Response(200, content=_TINY_PNG) if r.url.host == "tu.ewrewej.la" else httpx.Response(404))

    assert _fetch(url) is not None
    upstream_calls = len(seen)
    assert _fetch(url) is not None
    assert len(seen) == upstream_calls


def test_failed_url_is_not_retried_during_cooldown_then_retried_after(monkeypatch: pytest.MonkeyPatch, cache_root: Path) -> None:
    monkeypatch.setenv("COVER_FAIL_COOLDOWN_SEC", "600")
    seen = _serve(monkeypatch, lambda _r: httpx.Response(503))

    assert _fetch() is None
    assert _fetch() is None
    assert len(seen) == 1

    (marker,) = _cached_files(cache_root, ".fail")
    stale = time.time() - 601
    os.utime(marker, (stale, stale))
    assert _fetch() is None
    assert len(seen) == 2


def test_success_after_cooldown_clears_the_failure_marker(monkeypatch: pytest.MonkeyPatch, cache_root: Path) -> None:
    monkeypatch.setenv("COVER_FAIL_COOLDOWN_SEC", "0")
    responses = [httpx.Response(503), httpx.Response(200, content=_TINY_PNG)]
    _serve(monkeypatch, lambda _r: responses.pop(0))

    assert _fetch() is None
    assert _fetch() is not None
    assert _cached_files(cache_root, ".fail") == []


def test_corrupt_cache_file_is_discarded_and_refetched(monkeypatch: pytest.MonkeyPatch, cache_root: Path) -> None:
    seen = _serve(monkeypatch, lambda _r: httpx.Response(200, content=_TINY_PNG))
    assert _fetch() is not None
    (cached,) = _cached_files(cache_root, ".img")
    cached.write_bytes(b"<html>not an image</html>")

    again = _fetch()

    assert again is not None and again.data == _TINY_PNG
    assert len(seen) == 2
    assert cached.read_bytes() == _TINY_PNG
