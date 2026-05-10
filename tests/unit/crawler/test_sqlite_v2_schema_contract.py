from __future__ import annotations

import asyncio
from pathlib import Path

from crawler.db.sqlite import create_sqlite_pool, run_ddl

DDL = Path("crawler/db/ddl_sqlite.sql")


def _cols(rows: list[dict[str, object]]) -> set[str]:
    return {str(row["name"]) for row in rows}


def test_sqlite_v2_schema_contract(tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)

        async with pool.pool.acquire() as conn:
            article_cols = _cols(await conn.fetch("PRAGMA public.table_info('article')"))
            assert {"id", "tid", "source", "created_at", "updated_at"}.issubset(article_cols)
            assert "website" not in article_cols
            assert "create_time" not in article_cols
            assert "update_time" not in article_cols

            meta_cols = _cols(await conn.fetch("PRAGMA public.table_info('article_meta')"))
            assert "article_id" in meta_cols
            assert "tid" not in meta_cols

            flags_cols = _cols(await conn.fetch("PRAGMA public.table_info('article_flags')"))
            assert {"article_id", "emby", "favorite", "hidden"}.issubset(flags_cols)

            delivery_cols = _cols(await conn.fetch("PRAGMA crawler.table_info('crawler_delivery_tasks')"))
            assert "article_id" in delivery_cols
            assert "item_id" not in delivery_cols

            migration_cols = _cols(await conn.fetch("PRAGMA crawler.table_info('schema_migrations')"))
            assert {"id", "applied_at"}.issubset(migration_cols)

            trace_cols = _cols(await conn.fetch("PRAGMA crawler.table_info('detail_fetch_attempts')"))
            assert {"run_id", "job_id", "source", "step", "html_len", "magnet_count", "fetch_meta"}.issubset(trace_cols)

            discovered_cols = _cols(await conn.fetch("PRAGMA crawler.table_info('discovered_items')"))
            assert "article_id" in discovered_cols
            assert "tid" not in discovered_cols
            assert "source" in discovered_cols
            assert "website" not in discovered_cols

            tables = {str(row["name"]) for row in await conn.fetch("SELECT name FROM crawler.sqlite_master WHERE type='table'")}
            assert "crawler_items" not in tables
            assert "crawler_offline_tasks" not in tables

        await pool.close()

    asyncio.run(scenario())
