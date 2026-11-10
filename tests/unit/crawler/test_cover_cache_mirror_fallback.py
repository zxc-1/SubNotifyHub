from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

import pytest

from crawler import cover_cache, forum_image_mirrors
from crawler.cover_cache import _resolve_cover_candidate_pairs, get_or_build_cover
from crawler.db.sqlite import create_sqlite_pool, run_ddl

DDL = Path("crawler/db/ddl_sqlite.sql")
_TINY_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


@pytest.fixture(autouse=True)
def _fresh_preference(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(forum_image_mirrors, "_preferred_hosts", {})


def test_local_candidates_expand_to_mirrors_in_place_with_the_same_referer() -> None:
    pairs = _resolve_cover_candidate_pairs(
        external_cover_url="https://c0.jdbstatic.com/covers/a.jpg",
        external_referer="https://javdb.com/v/a",
        cover_url="",
        preview_images=json.dumps(["https://tu.ymawv.la/tupian/a.jpg", "https://imgfor80.me/b.jpg"]),
        referer="https://sht.example/t/1",
    )

    assert pairs == [
        ("https://c0.jdbstatic.com/covers/a.jpg", "https://javdb.com/v/a"),
        ("https://imgfor80.me/b.jpg", "https://sht.example/t/1"),
        ("https://tu.ymawv.la/tupian/a.jpg", "https://sht.example/t/1"),
        ("https://tu.ewrewej.la/tupian/a.jpg", "https://sht.example/t/1"),
        ("https://tu.ldkms.la/tupian/a.jpg", "https://sht.example/t/1"),
    ]


def test_cover_falls_back_to_a_reachable_mirror_and_later_covers_start_there(monkeypatch, tmp_path: Path) -> None:
    # 主域名 ymawv 连不上：封面应改从镜像下载、缓存真图（不是占位图）；
    # 下一篇帖子直接从成功过的镜像开始，不再先在 ymawv 上失败一次。
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        for tid in (9201, 9202):
            await pool.execute(
                """
                INSERT INTO public.article (tid, source, title, publish_date, magnet, preview_images, cover_url, detail_url, section)
                VALUES ($1, 'sehuatang', 't', '2026-04-24', 'magnet:x', $2, '', $3, '亚洲有码')
                """,
                tid,
                json.dumps([f"https://tu.ymawv.la/tupian/forum/{tid}.jpg"]),
                f"https://sht.example/t/{tid}",
            )

        calls: list[tuple[str, str | None]] = []

        async def fake_download(url: str, referer=None):  # type: ignore[no-untyped-def]
            calls.append((url, referer))
            return _TINY_PNG if url.startswith("https://tu.ldkms.la/") else None

        monkeypatch.setattr(cover_cache, "download_image", fake_download)
        monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))

        first = await get_or_build_cover(pool=pool, item_id=1, w=360, h=540, static_dir=Path("static"))
        assert first.path.name != "poster_placeholder.svg"
        assert first.path.exists()
        assert calls == [
            ("https://tu.ymawv.la/tupian/forum/9201.jpg", "https://sht.example/t/9201"),
            ("https://tu.ewrewej.la/tupian/forum/9201.jpg", "https://sht.example/t/9201"),
            ("https://tu.ldkms.la/tupian/forum/9201.jpg", "https://sht.example/t/9201"),
        ]

        calls.clear()
        second = await get_or_build_cover(pool=pool, item_id=2, w=360, h=540, static_dir=Path("static"))
        assert second.path.name != "poster_placeholder.svg"
        assert calls == [("https://tu.ldkms.la/tupian/forum/9202.jpg", "https://sht.example/t/9202")]
        await pool.close()

    asyncio.run(scenario())
