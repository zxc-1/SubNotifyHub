from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.item_query_handlers import _build_items_sql, _build_next_cursor, parse_items_query, query_items_page

pytestmark = pytest.mark.asyncio


async def _seeded_pool(tmp_path: Path) -> Any:
    pool = await create_sqlite_pool(str(tmp_path / "wall-sort.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    for tid in range(1, 41):
        # 每两行共用一个 created_at，验证同一时刻按 id 稳定排序。
        await pool.execute(
            """
            INSERT INTO public.article (tid, source, title, magnet, detail_url, section, created_at)
            VALUES ($1, $2, $3, '', $4, '亚洲有码', $5)
            """,
            tid,
            "sehuatang" if tid % 2 else "javdb",
            f"t{tid}",
            f"https://example.test/{tid}",
            f"2026-10-{(tid + 1) // 2:02d} 08:00:00",
        )
    return pool


def _page_sql(query: dict[str, Any], *, has_tasks: bool) -> tuple[str, list[Any]]:
    sql, params = _build_items_sql(has_tasks=has_tasks, query=query)
    if query["cursor_time"] is not None and query["cursor_id"] is not None:
        params.append(query["limit"])
        return f"{sql} LIMIT ${len(params)}", params
    params.extend([query["limit"], query["offset"]])
    return f"{sql} LIMIT ${len(params) - 1} OFFSET ${len(params)}", params


@pytest.mark.parametrize("has_tasks", [False, True])
@pytest.mark.parametrize("sort", ["newest", "oldest"])
@pytest.mark.parametrize("paging", ["offset", "cursor"])
async def test_wall_page_reads_article_in_index_order(tmp_path: Path, has_tasks: bool, sort: str, paging: str) -> None:
    # 41.5 万行时没有可用索引要整表排序：首页 185 ms、偏移 2 万 328 ms；走索引后都在 10 ms 内。
    pool = await _seeded_pool(tmp_path)
    cursor = ""
    if paging == "cursor":
        first_sql, first_params = _page_sql(parse_items_query(limit=10, sort=sort), has_tasks=has_tasks)
        cursor = _build_next_cursor(await pool.fetchall(first_sql, *first_params))
        assert cursor
    query = parse_items_query(limit=10, offset=0 if paging == "cursor" else 10, cursor=cursor, sort=sort)
    sql, params = _page_sql(query, has_tasks=has_tasks)

    plan = await pool.fetchall("EXPLAIN QUERY PLAN " + sql, *params)
    top_level = [str(row["detail"]) for row in plan if int(row["parent"]) == 0]

    assert any("idx_article_created_id" in detail for detail in top_level), top_level
    assert "USE TEMP B-TREE FOR ORDER BY" not in top_level, top_level


async def test_wall_order_breaks_created_at_ties_by_id(tmp_path: Path) -> None:
    pool = await _seeded_pool(tmp_path)

    newest = await query_items_page(pool, query=parse_items_query(limit=4), has_tasks=False)
    oldest = await query_items_page(pool, query=parse_items_query(limit=4, sort="oldest"), has_tasks=False)

    assert [row["tid"] for row in newest["rows"]] == [40, 39, 38, 37]
    assert [row["tid"] for row in oldest["rows"]] == [1, 2, 3, 4]
