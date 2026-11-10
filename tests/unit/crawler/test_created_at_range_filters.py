from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.item_handlers import home_json
from services.crawler.item_query_handlers import parse_items_query, query_items_page

pytestmark = pytest.mark.asyncio

_CEST = timezone(timedelta(hours=2))
_CET = timezone(timedelta(hours=1))
_EST = timezone(timedelta(hours=-5))


def _rows(now: datetime) -> list[tuple[datetime, str]]:
    """(真实 UTC 时刻, 库里的 created_at 写法)。离 24h / 7d 边界都留出 30 分钟以上。"""
    ago = [timedelta(hours=h) for h in (3, 25, 2, 24.5, 25, 23, 24 * 6, 24 * 7 + 1)]
    instants = [now - delta for delta in ago]
    texts = [
        instants[0].strftime("%Y-%m-%d %H:%M:%S"),  # 爬虫：CURRENT_TIMESTAMP，无后缀 UTC
        instants[1].astimezone(_CEST).strftime("%Y-%m-%d %H:%M:%S.%f") + "+02",  # 生产导入行：偏移只到小时
        instants[2].astimezone(_CEST).strftime("%Y-%m-%d %H:%M:%S.%f") + "+02",
        instants[3].astimezone(_CET).strftime("%Y-%m-%d %H:%M:%S") + "+01",  # 生产导入行：无小数秒
        instants[4].astimezone(_CEST).isoformat(),  # isoformat：T 分隔、+02:00
        instants[5].astimezone(_EST).strftime("%Y-%m-%d %H:%M:%S") + "-05:00",  # 负偏移：墙钟比 UTC 早
        instants[6].strftime("%Y-%m-%d %H:%M:%S"),
        instants[7].astimezone(_CEST).strftime("%Y-%m-%d %H:%M:%S.%f") + "+02",
    ]
    return list(zip(instants, texts, strict=True))


async def _seeded_pool(tmp_path: Path, rows: list[tuple[datetime, str]]) -> Any:
    pool = await create_sqlite_pool(str(tmp_path / "range-filters.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    for tid, (_instant, created_at) in enumerate(rows, start=1):
        await pool.execute(
            """
            INSERT INTO public.article (tid, source, title, magnet, detail_url, section, created_at)
            VALUES ($1, 'sehuatang', $2, '', $3, '亚洲有码', $4)
            """,
            tid,
            f"row {tid}",
            f"https://example.test/t/{tid}",
            created_at,
        )
    return pool


def _expected_tids(rows: list[tuple[datetime, str]], now: datetime, window: timedelta) -> list[int]:
    return [tid for tid, (instant, _text) in enumerate(rows, start=1) if instant >= now - window]


@pytest.mark.parametrize(("range_", "window"), [("24h", timedelta(hours=24)), ("7d", timedelta(days=7))])
async def test_items_range_filter_compares_true_utc_instants(tmp_path: Path, range_: str, window: timedelta) -> None:
    """导入行的 created_at 带时区偏移，24h / 7d 筛选要按真实时刻比较，不能拿墙钟字符串和 UTC 比。"""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    rows = _rows(now)
    pool = await _seeded_pool(tmp_path, rows)
    try:
        page = await query_items_page(pool, query=parse_items_query(range=range_, limit=200), has_tasks=False)
    finally:
        await pool.close()

    expected = _expected_tids(rows, now, window)
    assert sorted(int(row["tid"]) for row in page["rows"]) == expected
    assert page["total"] == len(expected)


@pytest.mark.parametrize(("range_", "window"), [("24h", timedelta(hours=24)), ("7d", timedelta(days=7))])
async def test_home_sections_range_filter_compares_true_utc_instants(tmp_path: Path, range_: str, window: timedelta) -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    rows = _rows(now)
    pool = await _seeded_pool(tmp_path, rows)

    async def _get_pool(_request: Any) -> Any:
        return pool

    try:
        result = await home_json(
            request=object(),
            range=range_,
            source="",
            get_pool=_get_pool,
            resp_ok=lambda data, meta=None: {"ok": True, "data": data, "meta": dict(meta or {})},
            resp_err=lambda code, message, details=None: {"ok": False, "error": {"code": code, "message": message}},
            now_ts=lambda: 1000.0,
            home_cache={},
            home_cache_ttl_s=60.0,
            utc_now=lambda: now,
        )
    finally:
        await pool.close()

    assert result["data"]["sections"] == [{"name": "亚洲有码", "count": len(_expected_tids(rows, now, window))}]
