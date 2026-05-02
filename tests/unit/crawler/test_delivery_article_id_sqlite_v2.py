from __future__ import annotations

import asyncio
from pathlib import Path

from crawler.cover_cache import get_or_build_cover
from crawler.db.sqlite import create_sqlite_pool, run_ddl
from crawler.queue.delivery import mark_delivery_failed
from crawler.subscriptions.store import enqueue_delivery_for_article, find_items_for_rule


DDL = Path("crawler/db/ddl_sqlite.sql")


def test_subscription_delivery_and_cover_use_article_id(tmp_path: Path) -> None:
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
