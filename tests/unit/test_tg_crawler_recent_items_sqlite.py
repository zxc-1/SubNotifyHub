"""TG 采集面板的查询在真实 SQLite 上跑：「最近入库」按真实时刻筛选，时间按本地时区显示。

爬虫库只有 SQLite。之前的用例把 _search_items 整个换掉，Postgres 写法的
`now() - ($1::int * interval '1 hour')` 一直没在 SQLite 上执行过，点「最近入库」必报语法错误。
"""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from tg_bot.features.crawler import handlers

_SHANGHAI = ZoneInfo("Asia/Shanghai")
_CEST = timezone(timedelta(hours=2))
_CET = timezone(timedelta(hours=1))
_EST = timezone(timedelta(hours=-5))


@pytest.fixture
def shanghai_local_tz(monkeypatch: pytest.MonkeyPatch):
    """生产容器 TZ=Asia/Shanghai；本地时区影响 astimezone() 的结果。"""
    if not hasattr(time, "tzset"):
        pytest.skip("当前平台不能切换进程时区")
    monkeypatch.setenv("TZ", "Asia/Shanghai")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def _rows(now: datetime) -> list[tuple[datetime, str]]:
    """(真实 UTC 时刻, 库里的 created_at 写法)。离 24 小时边界都留出 30 分钟以上。"""
    ago = [timedelta(hours=h) for h in (3, 25, 2, 24.5, 25, 23, 24 * 6)]
    instants = [now - delta for delta in ago]
    texts = [
        instants[0].strftime("%Y-%m-%d %H:%M:%S"),  # 爬虫：CURRENT_TIMESTAMP，无后缀 UTC
        instants[1].astimezone(_CEST).strftime("%Y-%m-%d %H:%M:%S.%f") + "+02",  # 导入行：墙钟按字符串比会落进 24 小时
        instants[2].astimezone(_CEST).strftime("%Y-%m-%d %H:%M:%S.%f") + "+02",
        instants[3].astimezone(_CET).strftime("%Y-%m-%d %H:%M:%S") + "+01",
        instants[4].astimezone(_CEST).isoformat(),  # T 分隔：按字符串比 'T' > ' '
        instants[5].astimezone(_EST).strftime("%Y-%m-%d %H:%M:%S") + "-05:00",  # 负偏移：墙钟按字符串比会掉出 24 小时
        instants[6].strftime("%Y-%m-%d %H:%M:%S"),
    ]
    return list(zip(instants, texts, strict=True))


async def _seeded_pool(tmp_path: Path, rows: list[tuple[datetime, str]]) -> Any:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    for tid, (_instant, created_at) in enumerate(rows, start=1):
        await pool.execute(
            """
            INSERT INTO public.article (tid, source, title, magnet, detail_url, section, created_at)
            VALUES ($1, 'sehuatang', $2, $3, $4, '亚洲有码', $5)
            """,
            tid,
            f"row {tid}",
            f"magnet:?xt=urn:btih:{tid:040d}",
            f"https://example.test/t/{tid}",
            created_at,
        )
    return pool


@pytest.mark.asyncio
async def test_recent_items_filters_by_true_utc_instant_on_sqlite(tmp_path: Path, shanghai_local_tz: None) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    rows = _rows(now)
    pool = await _seeded_pool(tmp_path, rows)

    items = await handlers._search_items(pool, "", page=0, recent_hours=24)

    expected = [tid for tid, (instant, _text) in enumerate(rows, start=1) if instant >= now - timedelta(hours=24)]
    assert expected == [1, 3, 6]
    assert sorted(int(it["tid"]) for it in items) == expected

    text = handlers._build_search_text("", items, page=0, recent_hours=24)
    crawled_local = rows[0][0].astimezone(_SHANGHAI).strftime("%Y-%m-%d %H:%M")
    assert "最近入库" in text and "最近 24 小时" in text
    assert f"tid=1 · {crawled_local}" in text


@pytest.mark.asyncio
async def test_keyword_and_id_search_still_work_on_sqlite(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    pool = await _seeded_pool(tmp_path, _rows(now))

    by_title = await handlers._search_items(pool, "ROW 3", page=0)
    assert [int(it["tid"]) for it in by_title] == [3]

    target = by_title[0]
    by_id = await handlers._search_items(pool, str(target["article_id"]), page=0)
    assert [int(it["tid"]) for it in by_id] == [3]

    first_page = await handlers._search_items(pool, "", page=0)
    second_page = await handlers._search_items(pool, "", page=1)
    assert len(first_page) == handlers._PAGE_SIZE
    assert len(second_page) == len(_rows(now)) - handlers._PAGE_SIZE
    assert not {it["article_id"] for it in first_page} & {it["article_id"] for it in second_page}


@pytest.mark.asyncio
async def test_item_detail_and_delivery_tasks_on_sqlite(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    pool = await _seeded_pool(tmp_path, _rows(now))
    article = (await handlers._search_items(pool, "row 1", page=0))[0]
    await pool.execute(
        """
        INSERT INTO crawler.crawler_delivery_tasks (id, article_id, deliver_to, magnet, save_path, status, last_error)
        VALUES ('task-1', $1, '115', $2, '/115/NSFW', 'failed', 'quota')
        """,
        article["article_id"],
        "magnet:?xt=urn:btih:" + "1".zfill(40),
    )

    item = await handlers._get_item(pool, str(article["article_id"]))
    assert item is not None and int(item["tid"]) == 1 and item["magnet"].startswith("magnet:?")

    tasks = await handlers._get_delivery_tasks(pool, str(article["article_id"]))
    assert [(t["status"], t["deliver_to"], t["save_path"], t["last_error"]) for t in tasks] == [("failed", "115", "/115/NSFW", "quota")]


def test_fmt_ts_shows_naive_db_times_as_utc_in_local_zone(shanghai_local_tz: None) -> None:
    # 库里不带时区的时间都是 UTC（CURRENT_TIMESTAMP / now()）；计划的 last_run_at 经 isoformat 变成字符串
    assert handlers._fmt_ts(datetime(2026, 12, 4, 16, 31, 5)) == "2026-12-05 00:31"
    assert handlers._fmt_ts("2026-12-04T16:47:23") == "2026-12-05 00:47"
    assert handlers._fmt_ts("2026-12-04 16:47:23") == "2026-12-05 00:47"
    assert handlers._fmt_ts(datetime(2026, 12, 4, 12, 0, tzinfo=_CEST)) == "2026-12-04 18:00"
    assert handlers._fmt_ts("2026-12-04T12:00:00+02:00") == "2026-12-04 18:00"
    assert handlers._fmt_ts(date(2026, 12, 4)) == "2026-12-04"
    assert handlers._fmt_ts(None) == "-"
    assert handlers._fmt_ts("") == "-"
    assert handlers._fmt_ts("昨天") == "昨天"
