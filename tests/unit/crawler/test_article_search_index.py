"""海报墙搜索走 trigram 全文索引：结果和原来的 LIKE 子串匹配一致，但不再整表扫。

开发库克隆（41.5 万篇）：LIKE 全扫一页 + 总数约 360 ms，trigram 索引 < 2 ms；索引约 112 MB，回填 6.4 s。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.item_query_handlers import _build_items_sql, parse_items_query, query_items_page

pytestmark = pytest.mark.asyncio

ROWS = [
    # (tid, title, number)
    (101, "Alpha Release 第一部", "ABC-123"),
    (102, "beta 发布 合集", "ABC-1234"),
    (103, "GAMMA 50% off", None),
    (104, "under_score 标题", "XYZ-001"),
    (105, 'quote "inside" here', None),
    (2024, "年份 2024 合集", "FC2-PPV-123456"),
    (107, "Ärger Ä umlaut", None),
]


async def _insert(pool: Any, tid: int, title: str, number: str | None) -> int:
    row = await pool.fetchone(
        "INSERT INTO public.article (tid, source, title, magnet, detail_url, number, created_at) VALUES ($1, 's', $2, '', $3, $4, $5) RETURNING id",
        tid,
        title,
        f"https://example.test/{tid}",
        number,
        f"2026-10-01 08:00:{tid % 60:02d}",
    )
    return int(row["id"])


async def _pool(tmp_path: Path, *, seed_before_ddl: bool = False) -> Any:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    if seed_before_ddl:
        # 老库：文章早就在了，索引表是升级后第一次启动才建
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        for trigger in ("article_trgm_ai", "article_trgm_ad", "article_trgm_au"):
            await pool.execute(f"DROP TRIGGER public.{trigger}")
        await pool.execute("DROP TABLE public.article_trgm")
        for row in ROWS:
            await _insert(pool, *row)
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        return pool
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    for row in ROWS:
        await _insert(pool, *row)
    return pool


def _like_expected(q: str) -> list[int]:
    """原来的语义：标题 / 番号大小写不敏感（仅 ASCII）子串、TID 子串、番号归一后相等。"""
    from services.crawler.numbering import extract_number

    num = extract_number(q)

    def ascii_lower(s: str) -> str:
        return "".join(c.lower() if c.isascii() else c for c in s)

    hit = []
    for tid, title, number in ROWS:
        if ascii_lower(q) in ascii_lower(title) or ascii_lower(q) in ascii_lower(number or "") or (num and (number or "") == num) or q in str(tid):
            hit.append(tid)
    return sorted(hit)


async def _search(pool: Any, q: str) -> tuple[list[int], int]:
    page = await query_items_page(pool, query=parse_items_query(limit=50, q=q), has_tasks=False)
    return sorted(int(row["tid"]) for row in page["rows"]), page["total"]


@pytest.mark.parametrize(
    "q",
    ["alpha", "ALPHA", "第一部", "abc-123", "abc123", "ABC-12", "2024", "023", "合集", "50%", "under_", 'quote "in', "um", "a", "zzz-none", "FC2-PPV-123456"],
)
@pytest.mark.parametrize("seed_before_ddl", [False, True])
async def test_search_matches_like_semantics(tmp_path: Path, q: str, seed_before_ddl: bool) -> None:
    pool = await _pool(tmp_path, seed_before_ddl=seed_before_ddl)

    tids, total = await _search(pool, q)

    assert tids == _like_expected(q)
    assert total == len(tids)


async def test_index_follows_insert_update_delete(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)

    new_id = await _insert(pool, 300, "fresh needle", None)
    assert (await _search(pool, "needle"))[0] == [300]

    await pool.execute("UPDATE public.article SET title = 'renamed thing' WHERE id = $1", new_id)
    assert (await _search(pool, "needle"))[0] == []
    assert (await _search(pool, "renamed"))[0] == [300]

    await pool.execute("UPDATE public.article SET number = 'QQQ-777' WHERE id = $1", new_id)
    assert (await _search(pool, "qqq-777"))[0] == [300]

    # 不碰索引列的 UPDATE 不重写索引，也不能把索引弄坏
    await pool.execute("UPDATE public.article SET updated_at = CURRENT_TIMESTAMP WHERE id = $1", new_id)
    assert (await _search(pool, "renamed"))[0] == [300]

    await pool.execute("DELETE FROM public.article WHERE id = $1", new_id)
    assert (await _search(pool, "renamed"))[0] == []
    # 索引和文章表对不上时这条直接报错
    await pool.execute("INSERT INTO public.article_trgm(article_trgm, rank) VALUES ('integrity-check', 1)")


async def test_rerunning_ddl_keeps_one_index_entry_per_article(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))

    assert (await _search(pool, "alpha"))[0] == [101]
    docs = await pool.fetchone("SELECT COUNT(*) AS n FROM public.article_trgm_docsize")
    assert int(docs["n"]) == len(ROWS)


async def test_search_reads_the_index_not_the_whole_table(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    for q in ("alpha", "abc123"):
        sql, params = _build_items_sql(has_tasks=False, query=parse_items_query(limit=5, q=q))
        plan = [str(row["detail"]) for row in await pool.fetchall("EXPLAIN QUERY PLAN " + sql, *params)]
        assert any("VIRTUAL TABLE INDEX" in d for d in plan), plan
        assert not any(d.startswith("SCAN a") and "INDEX" not in d for d in plan), plan
