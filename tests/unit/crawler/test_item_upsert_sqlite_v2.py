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
