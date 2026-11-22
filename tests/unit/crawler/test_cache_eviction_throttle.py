from __future__ import annotations

import asyncio
import base64
import json
import os
import time
from pathlib import Path

import httpx
import pytest

from crawler import cover_cache, forum_image_mirrors, preview_images
from crawler.cover_cache import CoverResult, get_or_build_cover
from crawler.db.sqlite import create_sqlite_pool, run_ddl
from crawler.preview_cache import fetch_cached_preview

DDL = Path("crawler/db/ddl_sqlite.sql")
_TINY_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
_PREVIEW_URL = "https://imgfor80.me/images/a.jpg"


@pytest.fixture(autouse=True)
def _offline_images(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_download(url: str, referer=None):  # type: ignore[no-untyped-def]
        return _TINY_PNG

    monkeypatch.setattr(forum_image_mirrors, "_preferred_hosts", {})
    monkeypatch.setattr(cover_cache, "download_image", fake_download)
    real_client = preview_images._http_client
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, content=_TINY_PNG))
    monkeypatch.setattr(preview_images, "_http_client", lambda: real_client(transport=transport))


@pytest.fixture()
def scans(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """每扫描一次缓存目录记一笔，扫描本身照常执行（含淘汰）。"""
    calls: list[int] = []
    real_scan = cover_cache.ensure_cache_limits

    def counted() -> None:
        calls.append(1)
        real_scan()

    monkeypatch.setattr(cover_cache, "ensure_cache_limits", counted)
    return calls


@pytest.fixture()
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [1000.0]
    monkeypatch.setattr(cover_cache, "_monotonic", lambda: now[0])
    return now


async def _seed_articles(tmp_path: Path, count: int):  # type: ignore[no-untyped-def]
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, DDL)
    for tid in range(1, count + 1):
        await pool.execute(
            """
            INSERT INTO public.article (tid, source, title, publish_date, magnet, preview_images, cover_url, detail_url, section)
            VALUES ($1, 'sehuatang', 't', '2026-04-24', 'magnet:x', $2, '', $3, '亚洲有码')
            """,
            tid,
            json.dumps([f"https://imgfor80.me/images/{tid}.jpg"]),
            f"https://sht.example/t/{tid}",
        )
    return pool


async def _cover(pool, item_id: int) -> CoverResult:  # type: ignore[no-untyped-def]
    result = await get_or_build_cover(pool=pool, item_id=item_id, w=360, h=540, static_dir=Path("static"))
    assert result.path.name != "poster_placeholder.svg"
    return result


def test_cover_hits_and_preview_stores_within_a_minute_scan_the_cache_once(tmp_path: Path, scans: list[int]) -> None:
    # 墙页每张卡片都请求一次封面：缓存命中也扫一遍整个目录，2 万个文件时单次约 0.5 秒，还卡在事件循环上
    async def scenario() -> None:
        pool = await _seed_articles(tmp_path, count=3)
        for _page_view in range(5):
            for item_id in (1, 2, 3):
                await _cover(pool, item_id)
        assert await fetch_cached_preview(_PREVIEW_URL) is not None
        await pool.close()

    asyncio.run(scenario())

    assert len(scans) == 1


def test_after_a_minute_the_next_request_scans_again_and_trims_least_recently_used_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, scans: list[int], clock: list[float]
) -> None:
    monkeypatch.setenv("COVER_CACHE_MAX_FILES", "2")
    root = tmp_path / "cover_cache"

    async def scenario() -> None:
        pool = await _seed_articles(tmp_path, count=3)
        covers = [(await _cover(pool, item_id)).path for item_id in (1, 2, 3)]
        # 一分钟内只扫第一次，这期间缓存会短暂超过上限
        assert len(scans) == 1
        assert all(path.exists() for path in covers)
        now = time.time()
        for age, path in zip((300, 200, 100), covers, strict=True):
            os.utime(path, (now - age, now - age))

        clock[0] += 61
        assert await fetch_cached_preview(_PREVIEW_URL) is not None
        assert len(scans) == 2
        assert [path.exists() for path in covers] == [False, False, True]
        assert len(list(root.glob("previews/**/*.img"))) == 1

        clock[0] += 61
        await _cover(pool, 3)
        assert len(scans) == 3
        await pool.close()

    asyncio.run(scenario())
