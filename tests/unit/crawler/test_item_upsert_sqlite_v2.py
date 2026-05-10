from __future__ import annotations

import asyncio
import json
from pathlib import Path

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from crawler.models.types import Item
from crawler.pipeline.item_upsert import upsert_item
from crawler.pipeline.job_persist_flow import ensure_discovered_table, upsert_discovered

DDL = Path("crawler/db/ddl_sqlite.sql")


def test_upsert_item_writes_article_id_schema(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)

        article_id = await upsert_item(
            pool,
            Item(
                source="sehuatang",
                external_id="ext-1",
                detail_url="https://example/detail/1",
                title="V2 Title",
                publish_date="2026-01-01",
                section="Section",
                category="Category",
                magnet="magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                size_mb=128,
                preview_urls=["https://img/1.jpg"],
                raw={"from": "test"},
            ),
        )

        assert article_id == "1"
        article = await pool.fetchone(
            """
            SELECT id, tid, source, title, magnet_hash, preview_images, created_at, updated_at
            FROM public.article
            WHERE id=$1
            """,
            1,
        )
        assert article["id"] == 1
        assert article["tid"] is None
        assert article["source"] == "sehuatang"
        assert article["magnet_hash"] == "0123456789abcdef0123456789abcdef01234567"
        assert json.loads(str(article["preview_images"])) == ["https://img/1.jpg"]
        assert article["created_at"] is not None
        assert article["updated_at"] is not None

        meta = await pool.fetchone(
            "SELECT article_id, raw FROM public.article_meta WHERE article_id=$1",
            1,
        )
        assert meta["article_id"] == 1
        assert json.loads(str(meta["raw"]))["raw"] == {"from": "test"}

        section = await pool.fetchone(
            "SELECT source, name FROM public.crawler_section WHERE source=$1 AND name=$2",
            "sehuatang",
            "Section",
        )
        assert section == {"source": "sehuatang", "name": "Section"}

        await pool.close()

    asyncio.run(scenario())


def test_upsert_discovered_writes_article_id_and_source(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await ensure_discovered_table(pool)

        await upsert_discovered(
            pool,
            key="discover-1",
            detail_url="https://example/detail/1",
            external_id="ext-1",
            title="Discovered",
            publish_date="2026-01-02",
            source="sehuatang",
            section="Section",
            category="Category",
            preview_images='["https://img/1.jpg"]',
            raw={"from": "discover"},
            status="materialized",
            article_id=42,
        )

        row = await pool.fetchone(
            """
            SELECT source, article_id, status
            FROM crawler.discovered_items
            WHERE key=$1
            """,
            "discover-1",
        )
        assert row == {"source": "sehuatang", "article_id": 42, "status": "materialized"}

        await pool.close()

    asyncio.run(scenario())


def test_upsert_item_matches_existing_x1080x_archiver_row_by_url_tid_without_overwriting_legacy_url(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        legacy_url = "https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288&archiver=1"
        await pool.execute(
            """
            INSERT INTO public.article
              (tid, source, title, publish_date, magnet, magnet_hash, preview_images, detail_url)
            VALUES
              (10302880000, 'x1080x', '旧标题', '2026-05-01',
               'magnet:?xt=urn:btih:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
               'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', '[]', $1)
            """,
            legacy_url,
        )

        article_id = await upsert_item(
            pool,
            Item(
                source="x1080x",
                external_id="1030288",
                detail_url="https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288&extra=page%3D2",
                title="新标题",
                publish_date="2026-05-02",
                magnet="magnet:?xt=urn:btih:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                raw={"identity_test": True},
            ),
        )

        assert article_id == "1"
        count_row = await pool.fetchone("SELECT COUNT(*) AS n FROM public.article")
        assert count_row["n"] == 1
        row = await pool.fetchone("SELECT title, tid, magnet_hash, detail_url FROM public.article WHERE id=1")
        assert row["title"] == "新标题"
        assert row["tid"] == 10302880000
        assert row["magnet_hash"] == "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
        assert row["detail_url"] == legacy_url
        meta = await pool.fetchone("SELECT raw FROM public.article_meta WHERE article_id=1")
        identity_meta = json.loads(str(meta["raw"]))["article_identity"]
        assert identity_meta == {
            "source_tid": 1030288,
            "canonical_detail_url": "https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288",
            "legacy_detail_url": "https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288&extra=page%3D2",
        }
        await pool.close()

    asyncio.run(scenario())


def test_upsert_item_keeps_same_source_same_magnet_distinct_detail_rows(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        magnet = "magnet:?xt=urn:btih:cccccccccccccccccccccccccccccccccccccccc"

        first_id = await upsert_item(
            pool,
            Item(
                source="demo",
                external_id="",
                detail_url="https://example/detail/one",
                title="标题一",
                publish_date="2026-05-01",
                magnet=magnet,
            ),
        )
        second_id = await upsert_item(
            pool,
            Item(
                source="demo",
                external_id="",
                detail_url="https://example/detail/two",
                title="标题二",
                publish_date="2026-05-01",
                magnet=magnet,
            ),
        )

        assert first_id != second_id
        rows = await pool.fetchall("SELECT title, detail_url, magnet_hash FROM public.article ORDER BY id")
        assert rows == [
            {
                "title": "标题一",
                "detail_url": "https://example/detail/one",
                "magnet_hash": "cccccccccccccccccccccccccccccccccccccccc",
            },
            {
                "title": "标题二",
                "detail_url": "https://example/detail/two",
                "magnet_hash": "cccccccccccccccccccccccccccccccccccccccc",
            },
        ]
        await pool.close()

    asyncio.run(scenario())
