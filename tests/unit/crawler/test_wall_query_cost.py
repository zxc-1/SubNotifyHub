"""海报墙一页只跑要用到的查询。

/posters 原来每次都跑四条：一页、COUNT、两条全表 DISTINCT（来源 / 板块）。DISTINCT 的结果只有
/posters/sections 用得到，/posters 和 /posters/refresh 都丢掉；COUNT 也总带着 flags / 投递任务的 JOIN。
41 万行时一页约 380 ms，其中 DISTINCT 约 160 ms、COUNT 的 JOIN 约 40 ms（无 JOIN 1.5 ms）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.item_query_handlers import fetch_poster_raw_meta, fetch_poster_sections, parse_items_query, query_items_page

pytestmark = pytest.mark.asyncio


class _RecordingPool:
    """真实连接池，只是把每条 SQL 记下来。"""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.sql: list[str] = []
        self.args: list[tuple[Any, ...]] = []

    async def fetchall(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.sql.append(" ".join(sql.split()))
        self.args.append(args)
        return await self.inner.fetchall(sql, *args)


async def _pool(tmp_path: Path) -> _RecordingPool:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    rows = [
        (1, "sehuatang", "中文字幕", "", "2026-10-30 10:00:03", 1),
        (2, "sehuatang", "", "亚洲有码", "2026-10-30 10:00:02", 0),
        (3, "x1080x", "中文字幕", "", "2026-10-30 10:00:01", 1),
        (4, "x1080x", "", "", "2026-10-30 10:00:00", 0),
    ]
    for tid, source, section, category, created_at, emby in rows:
        row = await pool.fetchone(
            "INSERT INTO public.article (tid, source, title, magnet, section, category, created_at, updated_at) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $7) RETURNING id",
            tid,
            source,
            f"T{tid}",
            f"magnet:?xt=urn:btih:{tid:040d}",
            section,
            category,
            created_at,
        )
        await pool.execute("INSERT INTO public.article_flags (article_id, emby) VALUES ($1, $2)", int(row["id"]), emby)
    return _RecordingPool(pool)


async def test_wall_page_runs_only_the_page_and_count_queries(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)

    page = await query_items_page(pool, query=parse_items_query(limit=2), has_tasks=True)

    assert [row["tid"] for row in page["rows"]] == [1, 2]
    assert page["total"] == 4
    assert len(pool.sql) == 2
    assert not any("DISTINCT" in sql for sql in pool.sql)


async def test_wall_count_joins_only_what_the_filters_use(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)

    plain = await query_items_page(pool, query=parse_items_query(limit=2), has_tasks=True)
    count_sql = pool.sql[-1]
    emby = await query_items_page(pool, query=parse_items_query(limit=2, emby="in"), has_tasks=True)
    emby_count_sql = pool.sql[-1]
    status = await query_items_page(pool, query=parse_items_query(limit=2, status="undelivered"), has_tasks=True)
    status_count_sql = pool.sql[-1]

    assert plain["total"] == 4 and emby["total"] == 2 and status["total"] == 4
    assert "COUNT(*)" in count_sql and "article_flags" not in count_sql and "crawler_delivery_tasks" not in count_sql
    assert "article_flags" in emby_count_sql
    assert "crawler_delivery_tasks" in status_count_sql


async def _count_plan(pool: _RecordingPool) -> list[str]:
    """最近一条（COUNT）SQL 的执行计划，按同样的参数。"""
    plan = await pool.inner.fetchall("EXPLAIN QUERY PLAN " + pool.sql[-1], *pool.args[-1])
    return [str(row["detail"]) for row in plan]


async def test_emby_in_count_starts_from_the_emby_flag_index(tmp_path: Path) -> None:
    """「在 Emby」的 COUNT 原来左连接 flags 再按 COALESCE(f.emby, 0) = 1 过滤，只能整表扫 article 逐行查 flags：
    真实 42 万行库 95 ms（加关键词 135 ms）。内连接加等值条件后从 flags 的 emby 索引出发只碰 9 千多行，5–7 ms。"""
    pool = await _pool(tmp_path)

    page = await query_items_page(pool, query=parse_items_query(limit=2, emby="in"), has_tasks=True)

    assert [row["tid"] for row in page["rows"]] == [1, 3]
    plan = await _count_plan(pool)
    # 按 emby 等值查索引（SEARCH ... emby=?），不是整个扫一遍 flags 索引或 article
    assert any(detail.startswith("SEARCH f") and "idx_article_flags_emby" in detail and "emby=?" in detail for detail in plan), plan
    assert not any(detail.startswith("SCAN") for detail in plan), plan


async def test_emby_counts_match_the_rows_shown(tmp_path: Path) -> None:
    # 没有标记行的文章不在 Emby：「在」不算它，「不在」要算它
    pool = await _pool(tmp_path)
    await pool.inner.execute(
        "INSERT INTO public.article (tid, source, title, magnet, section, created_at, updated_at) "
        "VALUES (5, 'sehuatang', 'T5', 'magnet:?xt=urn:btih:5', '中文字幕', '2026-10-29 10:00:00', '2026-10-29 10:00:00')"
    )

    for emby, section, expected in (("in", "", [1, 3]), ("out", "", [2, 4, 5]), ("in", "中文字幕", [1, 3]), ("out", "中文字幕", [5])):
        page = await query_items_page(pool, query=parse_items_query(limit=10, emby=emby, section=section), has_tasks=True)
        assert [row["tid"] for row in page["rows"]] == expected, (emby, section)
        assert page["total"] == len(expected), (emby, section)


async def test_poster_sections_lists_distinct_section_or_category(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)

    assert await fetch_poster_sections(pool) == ["中文字幕", "亚洲有码"]


async def test_poster_raw_meta_reads_a_whole_page_in_one_query(tmp_path: Path) -> None:
    """列表行没有 raw，x1080x / t66y 要补标题、链接、简介。原来每行调一次文章详情（还算候选评分、读第三方资料），
    一页 18 行这种就多 1.4 秒；现在整页一条查询只取 raw。"""
    pool = await _pool(tmp_path)
    ids = [int(row["id"]) for row in await pool.inner.fetchall("SELECT id FROM public.article ORDER BY tid")]
    await pool.inner.execute("INSERT INTO public.article_meta (article_id, raw) VALUES ($1, $2)", ids[0], '{"summary": "一"}')
    await pool.inner.execute("INSERT INTO public.article_meta (article_id, raw) VALUES ($1, $2)", ids[2], '{"summary": "三"}')
    pool.sql.clear()

    raw = await fetch_poster_raw_meta(pool, [str(ids[0]), str(ids[1]), str(ids[2])])

    assert len(pool.sql) == 1
    assert {key: json.loads(value)["summary"] for key, value in raw.items()} == {str(ids[0]): "一", str(ids[2]): "三"}
    assert await fetch_poster_raw_meta(pool, []) == {}
    assert len(pool.sql) == 1
