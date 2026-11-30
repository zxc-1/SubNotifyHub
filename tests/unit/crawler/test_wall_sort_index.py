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


def _page_steps(plan: list[Any]) -> list[str]:
    """挑这一页 id 的那段查询：决定要不要整表排序的是它，外层只是按序取这页的几行。"""
    page_ids = [int(row["id"]) for row in plan if str(row["detail"]).startswith(("MATERIALIZE page", "CO-ROUTINE page"))]
    assert page_ids, [str(row["detail"]) for row in plan]
    return [str(row["detail"]) for row in plan if int(row["parent"]) in page_ids]


@pytest.mark.parametrize("has_tasks", [False, True])
@pytest.mark.parametrize("sort", ["newest", "oldest"])
@pytest.mark.parametrize("paging", ["offset", "cursor"])
async def test_wall_page_reads_article_in_index_order(tmp_path: Path, has_tasks: bool, sort: str, paging: str) -> None:
    # 41.5 万行时没有可用索引要整表排序：首页 185 ms、偏移 2 万 328 ms；走索引后都在 10 ms 内。
    pool = await _seeded_pool(tmp_path)
    cursor = ""
    if paging == "cursor":
        first_sql, first_params = _build_items_sql(has_tasks=has_tasks, query=parse_items_query(limit=10, sort=sort))
        cursor = _build_next_cursor(await pool.fetchall(first_sql, *first_params))
        assert cursor
    query = parse_items_query(limit=10, offset=0 if paging == "cursor" else 10, cursor=cursor, sort=sort)
    sql, params = _build_items_sql(has_tasks=has_tasks, query=query)

    steps = _page_steps(await pool.fetchall("EXPLAIN QUERY PLAN " + sql, *params))

    assert any("idx_article_created_id" in detail for detail in steps), steps
    assert "USE TEMP B-TREE FOR ORDER BY" not in steps, steps


async def test_wall_order_breaks_created_at_ties_by_id(tmp_path: Path) -> None:
    pool = await _seeded_pool(tmp_path)

    newest = await query_items_page(pool, query=parse_items_query(limit=4), has_tasks=False)
    oldest = await query_items_page(pool, query=parse_items_query(limit=4, sort="oldest"), has_tasks=False)

    assert [row["tid"] for row in newest["rows"]] == [40, 39, 38, 37]
    assert [row["tid"] for row in oldest["rows"]] == [1, 2, 3, 4]


class _RecordingPool:
    """真实连接池，只是把每条 SQL 和参数记下来。"""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def fetchall(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.calls.append((sql, args))
        return await self.inner.fetchall(sql, *args)


# 板块筛选的海报墙一次加载里所有碰到板块的 SQL：一页、总数、板块下拉（DISTINCT）
_BOARD_LIST_SQL = "SELECT DISTINCT COALESCE(NULLIF(section,''), NULLIF(category,'')) AS s FROM public.article WHERE (section<>'' OR category<>'') ORDER BY 1"


async def test_board_filter_and_board_list_use_the_board_index(tmp_path: Path) -> None:
    """板块 = COALESCE(NULLIF(section,''), NULLIF(category,''))，原来没有能用的索引：真实 42 万行库按板块数总数
    67 ms、列出全部板块 145 ms（整表扫 + 临时 B 树去重）。按这个表达式建索引后都在 4 ms 内，建索引约 0.3 秒。"""
    pool = _RecordingPool(await _seeded_pool(tmp_path))

    page = await query_items_page(pool, query=parse_items_query(limit=10, section="亚洲有码"), has_tasks=True)
    assert page["total"] == 40
    statements = [(sql, args) for sql, args in pool.calls if "NULLIF" in sql]
    statements.append((_BOARD_LIST_SQL, ()))
    assert len(statements) >= 3

    for sql, args in statements:
        # 只看外层：投递任务子查询（has_tasks）里自带的临时排序和这里无关
        plan = await pool.inner.fetchall("EXPLAIN QUERY PLAN " + sql, *args)
        is_page = any(str(row["detail"]).startswith(("MATERIALIZE page", "CO-ROUTINE page")) for row in plan)
        top_level = _page_steps(plan) if is_page else [str(row["detail"]) for row in plan if int(row["parent"]) == 0]
        assert any("idx_article_board_created" in detail for detail in top_level), (sql, top_level)
        assert not any("USE TEMP B-TREE" in detail for detail in top_level), (sql, top_level)
        assert not any(detail.startswith("SCAN") and "INDEX" not in detail for detail in top_level), (sql, top_level)


async def test_board_index_keeps_section_falls_back_to_category(tmp_path: Path) -> None:
    pool = await _seeded_pool(tmp_path)
    await pool.execute(
        "INSERT INTO public.article (tid, source, title, magnet, detail_url, section, category, created_at) "
        "VALUES (101, 'sehuatang', 'c1', '', 'https://example.test/c1', '', '国产', '2026-11-01 08:00:00'), "
        "(102, 'sehuatang', 'c2', '', 'https://example.test/c2', '国产', '别的', '2026-11-01 09:00:00'), "
        "(103, 'sehuatang', 'c3', '', 'https://example.test/c3', '', '', '2026-11-01 10:00:00')"
    )

    page = await query_items_page(pool, query=parse_items_query(limit=10, section="国产"), has_tasks=False)
    boards = [str(row["s"]) for row in await pool.fetchall(_BOARD_LIST_SQL)]

    assert sorted(row["tid"] for row in page["rows"]) == [101, 102]
    assert page["total"] == 2
    assert boards == ["亚洲有码", "国产"]
