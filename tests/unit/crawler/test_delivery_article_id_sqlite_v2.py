from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

from crawler import cover_cache
from crawler.cover_cache import get_or_build_cover
from crawler.db.sqlite import create_sqlite_pool, run_ddl
from crawler.queue.delivery import mark_delivery_failed
from crawler.queue.enqueue import enqueue_delivery_for_article
from services.crawler.delivery_target import DeliveryTarget

DDL = Path("crawler/db/ddl_sqlite.sql")

# 1x1 透明 PNG，供 monkeypatch 的 download_image 返回可被 PIL 打开的合法图像字节。
_TINY_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


async def _insert_article_with_number(pool, *, tid: int, number: str, preview_images: str, detail_url: str) -> None:
    await pool.execute(
        """
        INSERT INTO public.article (
          tid, source, title, publish_date, magnet, preview_images, cover_url, detail_url,
          section, category, number, created_at, updated_at
        )
        VALUES ($1, 'x1080x', 'Cover Article', '2026-01-01', 'magnet:x', $2, '', $3, 'S', 'C', $4, now(), now())
        """,
        tid,
        preview_images,
        detail_url,
        number,
    )


async def _insert_external_cover(pool, *, number: str, cover_url: str, provider_url: str) -> None:
    await pool.execute(
        """
        INSERT INTO crawler.external_metadata_cache (
          provider, number, provider_url, cover_url, status, fetched_at, expires_at
        )
        VALUES ('javdb', $1, $2, $3, 'success', now(), '2999-01-01T00:00:00')
        """,
        number,
        provider_url,
        cover_url,
    )


def test_cover_prefers_external_vertical_cover_with_provider_referer(monkeypatch, tmp_path: Path) -> None:
    # 有 external_metadata_cache 竖封（status=success）时，代理应优先下载竖封，
    # 且带 JavDB provider_url 作 referer（绕防盗链），而非本地横版拼图。
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await _insert_article_with_number(
            pool,
            tid=9101,
            number="SSIS-101",
            preview_images='["https://local.example/wide.jpg"]',
            detail_url="https://sht.example/detail/9101",
        )
        await _insert_external_cover(
            pool,
            number="SSIS-101",
            cover_url="https://jdbimgs.example/covers/ssis-101.jpg",
            provider_url="https://javdb.com/v/abcde",
        )

        calls: list[tuple[str, str | None]] = []

        async def fake_download(url: str, referer=None):  # type: ignore[no-untyped-def]
            calls.append((url, referer))
            return _TINY_PNG

        monkeypatch.setattr(cover_cache, "download_image", fake_download)
        monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))

        cover = await get_or_build_cover(pool=pool, item_id=1, w=360, h=540, static_dir=Path("static"))

        assert calls, "应至少尝试下载一次封面"
        first_url, first_referer = calls[0]
        assert first_url == "https://jdbimgs.example/covers/ssis-101.jpg"
        assert first_referer == "https://javdb.com/v/abcde"
        assert cover.path.name != "poster_placeholder.svg"
        await pool.close()

    asyncio.run(scenario())


def test_cover_without_external_meta_keeps_local_candidate(monkeypatch, tmp_path: Path) -> None:
    # 无竖封缓存时，候选与现状等价：下载本地 preview_images，referer 为 detail_url。
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await _insert_article_with_number(
            pool,
            tid=9102,
            number="SSIS-102",
            preview_images='["https://local.example/wide.jpg"]',
            detail_url="https://sht.example/detail/9102",
        )

        calls: list[tuple[str, str | None]] = []

        async def fake_download(url: str, referer=None):  # type: ignore[no-untyped-def]
            calls.append((url, referer))
            return _TINY_PNG

        monkeypatch.setattr(cover_cache, "download_image", fake_download)
        monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))

        await get_or_build_cover(pool=pool, item_id=1, w=360, h=540, static_dir=Path("static"))

        assert calls, "应至少尝试下载一次封面"
        first_url, first_referer = calls[0]
        assert first_url == "https://local.example/wide.jpg"
        assert first_referer == "https://sht.example/detail/9102"
        await pool.close()

    asyncio.run(scenario())


def test_cover_refetches_when_external_portrait_appears_after_local_cache(monkeypatch, tmp_path: Path) -> None:
    # 先缓存本地横图，之后补全竖封：第二次请求须下载竖封，而非命中旧横图缓存。
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await _insert_article_with_number(
            pool,
            tid=9103,
            number="SSIS-103",
            preview_images='["https://local.example/wide.jpg"]',
            detail_url="https://sht.example/detail/9103",
        )

        calls: list[tuple[str, str | None]] = []

        async def fake_download(url: str, referer=None):  # type: ignore[no-untyped-def]
            calls.append((url, referer))
            return _TINY_PNG

        monkeypatch.setattr(cover_cache, "download_image", fake_download)
        monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))

        # 首次：无竖封，缓存本地横图。
        await get_or_build_cover(pool=pool, item_id=1, w=360, h=540, static_dir=Path("static"))
        assert calls[-1][0] == "https://local.example/wide.jpg"

        # 补全竖封后再次请求：应下载竖封，不复用横图缓存。
        await _insert_external_cover(
            pool,
            number="SSIS-103",
            cover_url="https://jdbimgs.example/covers/ssis-103.jpg",
            provider_url="https://javdb.com/v/ssis103",
        )
        calls.clear()
        cover = await get_or_build_cover(pool=pool, item_id=1, w=360, h=540, static_dir=Path("static"))

        assert calls, "补全竖封后应重新下载，而非命中旧横图缓存"
        assert calls[0][0] == "https://jdbimgs.example/covers/ssis-103.jpg"
        assert calls[0][1] == "https://javdb.com/v/ssis103"
        assert cover.path.name != "poster_placeholder.svg"
        await pool.close()

    asyncio.run(scenario())


def test_manual_delivery_and_cover_use_article_id(monkeypatch, tmp_path: Path) -> None:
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

        row = await pool.fetchone(
            """
            SELECT id, tid, magnet
            FROM public.article
            WHERE source=$1 AND section=$2 AND title LIKE $3
            """,
            "sehuatang",
            "Section",
            "%Article%",
        )
        assert row is not None
        assert str(row["id"]) == "1"
        assert int(row["tid"]) == 9001

        inserted = await enqueue_delivery_for_article(
            pool,
            article_id="1",
            target=DeliveryTarget(provider="cd2", save_path="/downloads"),
            magnet=str(row["magnet"]),
        )
        assert inserted is True

        task = await pool.fetchone(
            """
            SELECT article_id, deliver_to, save_path, directory_cid, target_key, meta
            FROM crawler.crawler_delivery_tasks
            WHERE id IS NOT NULL
            """
        )
        assert {key: task[key] for key in ("article_id", "deliver_to", "save_path", "directory_cid", "target_key")} == {
            "article_id": 1,
            "deliver_to": "cd2",
            "save_path": "/downloads",
            "directory_cid": None,
            "target_key": "cd2:path:/downloads",
        }
        assert json.loads(str(task["meta"])) == {
            "delivery_contract_version": 2,
            "delivery_target": {"provider": "cd2", "directory_cid": None, "save_path": "/downloads"},
        }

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
              id, article_id, deliver_to, magnet, save_path, directory_cid, target_key, status, meta
            )
            VALUES (
              'task-1', 1, 'cd2', 'magnet:old', '/downloads', NULL, 'legacy:cd2:/downloads', 'running', $1::jsonb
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
            SELECT article_id, magnet, status, last_error, target_key
            FROM crawler.crawler_delivery_tasks
            WHERE id='task-1'
            """
        )
        assert row["article_id"] == 2
        assert row["magnet"] == "magnet:new"
        assert row["status"] == "pending"
        assert "fallback_to_1" in str(row["last_error"])
        assert row["target_key"] == "legacy:cd2:/downloads"

        await pool.close()

    asyncio.run(scenario())


def test_explicit_delivery_failure_never_switches_candidate(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        meta = {
            "mode": "explicit",
            "requested_article_id": "1",
            "selected_article_id": "3",
            "candidates": [
                {"article_id": "3", "magnet": "magnet:chosen"},
                {"article_id": "2", "magnet": "magnet:best"},
            ],
            "candidate_index": 0,
            "candidate_attempt": 1,
            "candidate_max_attempt": 2,
        }
        await pool.execute(
            """
            INSERT INTO crawler.crawler_delivery_tasks (
              id, article_id, deliver_to, magnet, save_path, directory_cid, target_key, status, meta
            ) VALUES ('explicit-1', 3, '115', 'magnet:chosen', '', NULL, '115:default', 'running', $1::jsonb)
            """,
            meta,
        )

        await mark_delivery_failed(
            pool,
            {
                "id": "explicit-1",
                "article_id": 3,
                "deliver_to": "115",
                "target_key": "115:default",
                "meta": meta,
            },
            error="remote_failed",
            next_run_after_sec=1,
        )

        row = await pool.fetchone("SELECT article_id, magnet, last_error FROM crawler.crawler_delivery_tasks WHERE id='explicit-1'")
        assert row["article_id"] == 3
        assert row["magnet"] == "magnet:chosen"
        assert "fallback_to" not in str(row["last_error"])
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
            target=DeliveryTarget(provider="cd2", save_path="/downloads"),
            magnet="magnet:?xt=urn:btih:abcdefabcdefabcdefabcdefabcdefabcdefabcd",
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
