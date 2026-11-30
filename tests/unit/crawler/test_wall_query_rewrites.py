"""海报墙查询的等价改写：结果必须和逐行算出来的一致，同时不再整表读。

41.5 万行开发库上实测：板块列表冷启动 2–4 s / 热 210 ms → 1.4 ms；末页 131 ms → 6 ms；
「不在 Emby」总数 99 ms → 6 ms；投递任务 2 万条时第一页 33 ms → 2.5 ms。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.item_query_handlers import (
    _build_items_sql,
    _build_next_cursor,
    fetch_poster_sections,
    parse_items_query,
    query_items_page,
)

pytestmark = pytest.mark.asyncio

_SECTIONS = ["亚洲有码", "", "中文字幕", "", None]
_CATEGORIES = ["", "欧美", "别的", "", None]


def _article(n: int) -> dict[str, Any]:
    return {
        "id": n,
        "tid": 1000 + n,
        "source": "sehuatang" if n % 3 else "x1080x",
        "title": f"title-{n}" + (" needle" if n % 5 == 0 else ""),
        "section": _SECTIONS[n % 5],
        "category": _CATEGORIES[n % 5],
        # 每两行共用一个 created_at：同一时刻要按 id 稳定排序
        "created_at": f"2026-10-{(n + 1) // 2:02d} 08:00:00",
        # 0 / 1 / 没有标记行 三种都要有
        "emby": {0: 1, 1: 0, 2: None}[n % 3],
    }


def _tasks(n: int) -> list[tuple[str, str]]:
    """(updated_at, status)，新的在后。"""
    if n % 4 == 0:
        return []
    if n % 4 == 1:
        return [("2026-10-01 00:00:00", "failed"), ("2026-10-02 00:00:00", "success")]
    if n % 4 == 2:
        return [("2026-10-03 00:00:00", "failed")]
    return [("2026-10-04 00:00:00", "pending"), ("2026-10-05 00:00:00", "RUNNING"), ("2026-10-01 00:00:00", "success")]


ARTICLES = [_article(n) for n in range(1, 41)]


async def _seeded_pool(tmp_path: Path) -> Any:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    for a in ARTICLES:
        await pool.execute(
            "INSERT INTO public.article (id, tid, source, title, magnet, detail_url, section, category, created_at) "
            "VALUES ($1, $2, $3, $4, '', $5, $6, $7, $8)",
            a["id"],
            a["tid"],
            a["source"],
            a["title"],
            f"https://example.test/{a['id']}",
            a["section"],
            a["category"],
            a["created_at"],
        )
        if a["emby"] is not None:
            await pool.execute("INSERT INTO public.article_flags (article_id, emby) VALUES ($1, $2)", a["id"], a["emby"])
        for i, (updated_at, status) in enumerate(_tasks(a["id"])):
            await pool.execute(
                "INSERT INTO crawler.crawler_delivery_tasks (id, article_id, deliver_to, magnet, save_path, target_key, status, created_at, updated_at) "
                "VALUES ($1, $2, '115', 'm', '/', $3, $4, $5, $5)",
                f"t-{a['id']}-{i}",
                a["id"],
                f"k{i}",
                status,
                updated_at,
            )
    return pool


def _expected_task_fields(n: int) -> dict[str, Any]:
    tasks = _tasks(n)
    if not tasks:
        return {"delivered": 0, "failed": 0, "tasks_count": 0, "last_task_status": "", "last_task_at": None}
    updated_at, status = max(tasks)
    return {
        "delivered": int(status.lower() == "success"),
        "failed": int(status.lower() == "failed"),
        "tasks_count": len(tasks),
        "last_task_status": status,
        "last_task_at": updated_at,
    }


def _matches(a: dict[str, Any], *, q: str, source: str, section: str, emby: str, status: str) -> bool:
    fields = _expected_task_fields(a["id"])
    board = a["section"] or a["category"]
    queued = fields["last_task_status"].lower() in {"pending", "running", "submitted"}
    return all(
        (
            not q or q in a["title"].lower() or q in str(a["tid"]),
            not source or a["source"] == source,
            not section or board == section,
            emby != "in" or a["emby"] == 1,
            emby != "out" or not a["emby"],
            status != "delivered" or fields["delivered"] == 1,
            status != "queued" or (fields["delivered"] == 0 and queued),
            status != "failed" or (fields["delivered"] == 0 and fields["failed"] == 1 and not queued),
            status != "undelivered" or fields["tasks_count"] == 0,
        )
    )


def _expected_ids(*, sort: str = "newest", q: str = "", source: str = "", section: str = "", emby: str = "", status: str = "") -> list[int]:
    hit = [a for a in ARTICLES if _matches(a, q=q, source=source, section=section, emby=emby, status=status)]
    hit.sort(key=lambda a: (a["created_at"], a["id"]), reverse=sort == "newest")
    return [a["id"] for a in hit]


_FILTERS: list[dict[str, str]] = [
    {},
    {"sort": "oldest"},
    {"q": "needle"},
    {"q": "1017"},
    {"source": "x1080x"},
    {"section": "欧美"},
    {"emby": "in"},
    {"emby": "out"},
    {"status": "delivered"},
    {"status": "queued"},
    {"status": "failed"},
    {"status": "undelivered"},
    {"emby": "out", "section": "亚洲有码", "sort": "oldest"},
    {"emby": "in", "status": "failed", "q": "title"},
]


@pytest.mark.parametrize("filters", _FILTERS, ids=lambda f: ",".join(f"{k}={v}" for k, v in f.items()) or "none")
@pytest.mark.parametrize("offset", [0, 3, 500])
async def test_page_and_total_match_row_by_row_result(tmp_path: Path, filters: dict[str, str], offset: int) -> None:
    pool = await _seeded_pool(tmp_path)
    expected = _expected_ids(**filters)

    page = await query_items_page(pool, query=parse_items_query(limit=7, offset=offset, **filters), has_tasks=True)

    assert [row["article_id"] for row in page["rows"]] == expected[offset : offset + 7]
    assert page["total"] == len(expected)
    for row in page["rows"]:
        fields = _expected_task_fields(row["article_id"])
        assert int(row["delivered"]) == fields["delivered"]
        assert int(row["failed"]) == fields["failed"]
        assert int(row["tasks_count"]) == fields["tasks_count"]
        assert row["last_task_status"] == fields["last_task_status"]
        assert (str(row["last_task_at"])[:19].replace("T", " ") if row["last_task_at"] else None) == fields["last_task_at"]
        article = next(a for a in ARTICLES if a["id"] == row["article_id"])
        assert row["title"] == article["title"]
        assert int(row["emby"]) == (article["emby"] or 0)


@pytest.mark.parametrize("has_tasks", [False, True])
async def test_page_without_task_table_keeps_task_columns_empty(tmp_path: Path, has_tasks: bool) -> None:
    pool = await _seeded_pool(tmp_path)

    page = await query_items_page(pool, query=parse_items_query(limit=3), has_tasks=has_tasks)

    assert [row["article_id"] for row in page["rows"]] == _expected_ids()[:3]
    if not has_tasks:
        assert all(not row["delivered"] and row["tasks_count"] == 0 and row["last_task_status"] == "" for row in page["rows"])


async def test_cursor_paging_walks_every_row_once(tmp_path: Path) -> None:
    pool = await _seeded_pool(tmp_path)
    seen: list[int] = []
    cursor = ""
    for _ in range(20):
        page = await query_items_page(pool, query=parse_items_query(limit=9, cursor=cursor), has_tasks=True)
        if not page["rows"]:
            break
        seen.extend(row["article_id"] for row in page["rows"])
        cursor = _build_next_cursor(page["rows"])
    assert seen == _expected_ids()


async def _plan(pool: Any, query: dict[str, Any], *, has_tasks: bool = True) -> list[dict[str, Any]]:
    sql, params = _build_items_sql(has_tasks=has_tasks, query=query)
    return [dict(row) for row in await pool.fetchall("EXPLAIN QUERY PLAN " + sql, *params)]


async def test_offset_skips_rows_through_the_covering_index(tmp_path: Path) -> None:
    """跳过 OFFSET 时只读索引：原来每跳一行都要回表取整行再连 flags，末页 131 ms。"""
    pool = await _seeded_pool(tmp_path)

    details = [str(row["detail"]) for row in await _plan(pool, parse_items_query(limit=5, offset=20))]

    assert any("COVERING INDEX idx_article_created_id" in d for d in details), details


async def test_page_only_aggregates_tasks_of_its_own_articles(tmp_path: Path) -> None:
    """没有状态筛选时不把投递任务整表分组：任务 2 万条时第一页 33 ms → 2.5 ms。"""
    pool = await _seeded_pool(tmp_path)

    details = [str(row["detail"]) for row in await _plan(pool, parse_items_query(limit=5))]

    assert not any(d.startswith("SCAN t ") or d == "SCAN t" for d in details), details
    assert any("idx_delivery_article_id" in d and d.startswith("SEARCH t ") for d in details), details
    assert sum("CORRELATED SCALAR SUBQUERY" in d for d in details) == 1, details


async def test_emby_out_total_does_not_probe_flags_row_by_row(tmp_path: Path) -> None:
    """「不在 Emby」总数 = 总数 − 在 Emby 数；原来左连接 + COALESCE 要逐行查 flags（41.5 万行 99 ms）。"""
    pool = await _seeded_pool(tmp_path)
    seen: list[str] = []
    fetchall = pool.fetchall

    async def recording(sql: str, *args: Any) -> list[Any]:
        seen.append(" ".join(sql.split()))
        return await fetchall(sql, *args)

    pool.fetchall = recording

    page = await query_items_page(pool, query=parse_items_query(limit=2, emby="out"), has_tasks=False)

    counts = [sql for sql in seen if "COUNT(*)" in sql]
    assert page["total"] == len(_expected_ids(emby="out"))
    assert not any("LEFT JOIN public.article_flags" in sql for sql in counts), counts


async def test_sections_keep_order_and_values_and_never_scan_the_table(tmp_path: Path) -> None:
    pool = await _seeded_pool(tmp_path)
    seen: list[str] = []
    fetchall = pool.fetchall

    async def recording(sql: str, *args: Any) -> list[Any]:
        seen.append(sql)
        return await fetchall(sql, *args)

    pool.fetchall = recording

    sections = await fetch_poster_sections(pool)

    assert sections == sorted({a["section"] or a["category"] for a in ARTICLES if a["section"] or a["category"]})
    assert len(seen) == 1
    plan = [str(row["detail"]) for row in await fetchall("EXPLAIN QUERY PLAN " + seen[0])]
    assert any("idx_article_board_created" in d for d in plan), plan
    assert not any(d.startswith("SCAN article") for d in plan), plan


async def test_sections_on_an_empty_table(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    assert await fetch_poster_sections(pool) == []
