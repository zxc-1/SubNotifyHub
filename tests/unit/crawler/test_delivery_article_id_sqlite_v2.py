from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

from crawler.cover_cache import get_or_build_cover
from crawler.db.sqlite import create_sqlite_pool, run_ddl
from crawler.queue.delivery import mark_delivery_failed
from crawler.subscriptions.store import enqueue_delivery_for_article, find_items_for_rule

DDL = Path("crawler/db/ddl_sqlite.sql")


def test_subscription_delivery_and_cover_use_article_id(monkeypatch, tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await pool.execute(
            """
            INSERT INTO public.article (
              tid, source, title, publish_date, magnet, preview_images, detail_url,
              section, category, created_at, updated_at
            )
            VALUES (
              9001, 'sehuatang', 'V2 Article', '2026-01-01',
              'magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567',
              '', 'https://example/detail/9001',
              'Section', 'Category', now(), now()
            )
            """
        )

        rows = await find_items_for_rule(
            pool,
            source="sehuatang",
            section="Section",
            keywords=["Article"],
            updated_after=None,
            limit=10,
        )
        assert [str(row["id"]) for row in rows] == ["1"]
        assert [int(row["tid"]) for row in rows] == [9001]

        inserted = await enqueue_delivery_for_article(
            pool,
            article_id="1",
            subscription_id=None,
            deliver_to="cd2",
            magnet=str(rows[0]["magnet"]),
            save_path="/downloads",
        )
        assert inserted is True

        task = await pool.fetchone(
            """
            SELECT article_id, deliver_to, save_path
            FROM crawler.crawler_delivery_tasks
            WHERE id IS NOT NULL
            """
        )
        assert task == {"article_id": 1, "deliver_to": "cd2", "save_path": "/downloads"}

        monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))
        cover = await get_or_build_cover(
            pool=pool,
            item_id=1,
            w=360,
            h=540,
            static_dir=Path("static"),
        )
        assert cover.path.name == "poster_placeholder.svg"

        await pool.close()

    asyncio.run(scenario())


def test_delivery_fallback_candidate_switches_article_id(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks (
              id, article_id, deliver_to, magnet, save_path, status, meta
            )
            VALUES (
              'task-1', 1, 'cd2', 'magnet:old', '/downloads', 'running', $1::jsonb
            )
            """,
            {
                "candidates": [
                    {"article_id": "1", "magnet": "magnet:old"},
                    {"article_id": "2", "magnet": "magnet:new"},
                ],
                "candidate_index": 0,
                "candidate_attempt": 1,
                "candidate_max_attempt": 2,
            },
        )

        await mark_delivery_failed(
            pool,
            {
                "id": "task-1",
                "article_id": 1,
                "deliver_to": "cd2",
                "save_path": "/downloads",
                "meta": {
                    "candidates": [
                        {"article_id": "1", "magnet": "magnet:old"},
                        {"article_id": "2", "magnet": "magnet:new"},
                    ],
                    "candidate_index": 0,
                    "candidate_attempt": 1,
                    "candidate_max_attempt": 2,
                },
            },
            error="boom",
            next_run_after_sec=1,
        )

        row = await pool.fetchone(
            """
            SELECT article_id, magnet, status, last_error
            FROM crawler.crawler_delivery_tasks
            WHERE id='task-1'
            """
        )
        assert row["article_id"] == 2
        assert row["magnet"] == "magnet:new"
        assert row["status"] == "pending"
        assert "fallback_to_1" in str(row["last_error"])

        await pool.close()

    asyncio.run(scenario())


def test_cover_cache_tries_hxmmdd_then_falls_back_to_imgfor80(monkeypatch, tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await pool.execute(
            """
            INSERT INTO public.article (
              tid, source, title, publish_date, magnet, preview_images, detail_url,
              section, category, created_at, updated_at
            )
            VALUES (
              9002, 'x1080x', 'Nested Preview Images', '2026-01-01',
              'magnet:?xt=urn:btih:abcdefabcdefabcdefabcdefabcdefabcdefabcd',
              $1,
              'https://example/detail/9002',
              'Section', 'Category', now(), now()
            )
            """,
            '["https://www.hxmmdd.com/pics/off/demo.jpg,https://imgfor80.me/images/demo_s.jpg"]',
        )

        seen: list[tuple[str, str | None]] = []
        png_bytes = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAIAAAADCAIAAAA2iEnWAAAAEklEQVR4nGP8z4AATAxEcQAz0QEHOoQ+uAAAAABJRU5ErkJggg==")

        async def fake_download(url: str, referer: str | None = None) -> bytes | None:
            seen.append((url, referer))
            if "hxmmdd.com" in url:
                return None
            return png_bytes

        monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))
        monkeypatch.setattr("crawler.cover_cache.download_image", fake_download)

        cover = await get_or_build_cover(
            pool=pool,
            item_id=1,
            w=360,
            h=540,
            static_dir=Path("static"),
        )

        assert cover.path.suffix == ".webp"
        assert cover.mime == "image/webp"
        assert seen == [
            ("https://www.hxmmdd.com/pics/off/demo.jpg", "https://example/detail/9002"),
            ("https://imgfor80.me/images/demo_s.jpg", "https://example/detail/9002"),
        ]

        failures = json.loads((tmp_path / "cover_cache" / "failures.json").read_text(encoding="utf-8"))
        assert list(failures) == ["https://www.hxmmdd.com/pics/off/demo.jpg"]

        await pool.close()

    asyncio.run(scenario())


def test_cover_cache_prefers_article_cover_url_before_preview_images(monkeypatch, tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await pool.execute(
            """
            INSERT INTO public.article (
              tid, source, title, publish_date, magnet, preview_images, cover_url, detail_url,
              section, category, created_at, updated_at
            )
            VALUES (
              9005, 'x1080x', 'Explicit Cover Preferred', '2026-01-01',
              'magnet:?xt=urn:btih:dddddddddddddddddddddddddddddddddddddddd',
              '["https://imgfor80.me/images/demo_s.jpg"]',
              'https://www.hxmmdd.com/pics/off/explicit-cover.jpg',
              'https://example/detail/9005',
              'Section', 'Category', now(), now()
            )
            """
        )

        seen: list[tuple[str, str | None]] = []
        png_bytes = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAIAAAADCAIAAAA2iEnWAAAAEklEQVR4nGP8z4AATAxEcQAz0QEHOoQ+uAAAAABJRU5ErkJggg==")

        async def fake_download(url: str, referer: str | None = None) -> bytes | None:
            seen.append((url, referer))
            return png_bytes

        monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))
        monkeypatch.setattr("crawler.cover_cache.download_image", fake_download)

        cover = await get_or_build_cover(
            pool=pool,
            item_id=1,
            w=360,
            h=540,
            static_dir=Path("static"),
        )

        assert cover.path.suffix == ".webp"
        assert seen == [
            ("https://www.hxmmdd.com/pics/off/explicit-cover.jpg", "https://example/detail/9005"),
        ]

        await pool.close()

    asyncio.run(scenario())


def test_cover_cache_stores_raw_image_when_pillow_missing(monkeypatch, tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await pool.execute(
            """
            INSERT INTO public.article (
              tid, source, title, publish_date, magnet, preview_images, detail_url,
              section, category, created_at, updated_at
            )
            VALUES (
              9003, 'x1080x', 'Raw Cover Fallback', '2026-01-01',
              'magnet:?xt=urn:btih:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
              'https://imgfor80.me/images/demo_s.jpg',
              'https://example/detail/9003',
              'Section', 'Category', now(), now()
            )
            """
        )

        jpeg_bytes = b"\xff\xd8\xff\xe0" + b"raw-jpeg-demo"

        async def fake_download(url: str, referer: str | None = None) -> bytes | None:
            assert url == "https://imgfor80.me/images/demo_s.jpg"
            assert referer == "https://example/detail/9003"
            return jpeg_bytes

        monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))
        monkeypatch.setattr("crawler.cover_cache.Image", None)
        monkeypatch.setattr("crawler.cover_cache.download_image", fake_download)

        cover = await get_or_build_cover(
            pool=pool,
            item_id=1,
            w=360,
            h=540,
            static_dir=Path("static"),
        )

        assert cover.path.suffix == ".jpeg"
        assert cover.mime == "image/jpeg"
        assert cover.path.read_bytes() == jpeg_bytes

        await pool.close()

    asyncio.run(scenario())


def test_cover_cache_ignores_cooldown_when_only_raw_fallback_is_available(monkeypatch, tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await pool.execute(
            """
            INSERT INTO public.article (
              tid, source, title, publish_date, magnet, preview_images, detail_url,
              section, category, created_at, updated_at
            )
            VALUES (
              9004, 'x1080x', 'Cooldown Bypass', '2026-01-01',
              'magnet:?xt=urn:btih:cccccccccccccccccccccccccccccccccccccccc',
              'https://imgfor80.me/images/demo2_s.jpg',
              'https://example/detail/9004',
              'Section', 'Category', now(), now()
            )
            """
        )

        cache_root = tmp_path / "cover_cache"
        cache_root.mkdir(parents=True, exist_ok=True)
        (cache_root / "failures.json").write_text(
            json.dumps({"https://imgfor80.me/images/demo2_s.jpg": 9999999999}),
            encoding="utf-8",
        )

        jpeg_bytes = b"\xff\xd8\xff\xe0" + b"raw-jpeg-bypass"

        async def fake_download(url: str, referer: str | None = None) -> bytes | None:
            assert url == "https://imgfor80.me/images/demo2_s.jpg"
            assert referer == "https://example/detail/9004"
            return jpeg_bytes

        monkeypatch.setenv("COVER_CACHE_DIR", str(cache_root))
        monkeypatch.setattr("crawler.cover_cache.Image", None)
        monkeypatch.setattr("crawler.cover_cache.download_image", fake_download)

        cover = await get_or_build_cover(
            pool=pool,
            item_id=1,
            w=360,
            h=540,
            static_dir=Path("static"),
        )

        assert cover.path.suffix == ".jpeg"
        assert cover.path.read_bytes() == jpeg_bytes

        await pool.close()

    asyncio.run(scenario())


def test_enqueue_delivery_for_article_parses_false_string_notify_enabled(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await pool.execute(
            """
            INSERT INTO public.article (
              tid, source, title, publish_date, magnet, preview_images, detail_url,
              section, category, created_at, updated_at
            )
            VALUES (
              9002, 'sehuatang', 'Notify Flag Article', '2026-01-01',
              'magnet:?xt=urn:btih:abcdefabcdefabcdefabcdefabcdefabcdefabcd',
              '', 'https://example/detail/9002',
              'Section', 'Category', now(), now()
            )
            """
        )

        inserted = await enqueue_delivery_for_article(
            pool,
            article_id="1",
            subscription_id=None,
            deliver_to="cd2",
            magnet="magnet:?xt=urn:btih:abcdefabcdefabcdefabcdefabcdefabcdefabcd",
            save_path="/downloads",
            notify_enabled="false",  # type: ignore[arg-type]
        )

        row = await pool.fetchone(
            """
            SELECT notify_success, notify_failed
            FROM crawler.crawler_delivery_tasks
            WHERE article_id=1
            """
        )
        assert inserted is True
        assert row == {"notify_success": False, "notify_failed": False}
        await pool.close()

    asyncio.run(scenario())
