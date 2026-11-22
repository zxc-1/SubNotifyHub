from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.dashboard_service import _CREATED_AT_UTC, CrawlerDashboardService
from services.crawler.handler_context import CrawlerHandlerContext

pytestmark = pytest.mark.asyncio


class _Pool:
    def __init__(self) -> None:
        self.daily_sql = ""

    async def fetchall(self, sql: str, *args: Any) -> list[dict[str, Any]]:  # noqa: ARG002
        if "GROUP BY 1, 2" in sql:
            self.daily_sql = sql
            return [
                {"bucket_idx": 1, "source": "sehuatang", "c": 3},
                {"bucket_idx": 0, "source": "x1080x", "c": 2},
            ]
        if "GROUP BY 1" in sql:
            return [{"name": "亚洲无码", "count": 5}]
        return []

    async def fetchone_optional(self, sql: str, *args: Any) -> dict[str, Any] | None:  # noqa: ARG002
        return None


async def test_task_dashboard_daily_matches_frontend_shape_and_uses_parseable_sqlite_dates() -> None:
    pool = _Pool()

    async def _get_pool(_request: Any) -> _Pool:
        return pool

    ctx = CrawlerHandlerContext(
        request=SimpleNamespace(),
        get_pool=_get_pool,
        resp_ok=lambda data=None, **kw: {"ok": True, "data": data, "meta": kw},
        resp_err=lambda *a, **kw: {"ok": False, "error": {"args": a, **kw}},
    )

    result = await CrawlerDashboardService(ctx).task_dashboard(range="month")
    data = result["data"]

    assert f"julianday({_CREATED_AT_UTC})" in pool.daily_sql
    assert data["daily"][-2]["by_source"]["sht"] == 3
    assert data["daily"][-2]["total"] == 3
    assert data["daily"][-1]["by_source"]["x1080x"] == 2
    assert data["daily"][-1]["total"] == 2
    assert data["sections"] == [{"name": "亚洲无码", "value": 5}]


async def test_task_dashboard_buckets_offset_timestamps_by_their_utc_instant(tmp_path: Path) -> None:
    """爬虫入库的 created_at 是无后缀 UTC；导入行保留源库写法，带时区偏移（"+02" / "+01:00" / isoformat）。
    节奏钟按 UTC 小时分桶、前端再换算本地时，带偏移的行要先换成 UTC 时刻，不能把墙钟当 UTC。"""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    recent = now - timedelta(hours=3)
    fresh = now - timedelta(hours=1)
    stale = now - timedelta(hours=25)
    cest = timezone(timedelta(hours=2))
    cet = timezone(timedelta(hours=1))
    created = [
        recent.strftime("%Y-%m-%d %H:%M:%S"),  # 爬虫：CURRENT_TIMESTAMP
        recent.astimezone(cest).strftime("%Y-%m-%d %H:%M:%S.%f") + "+02",  # PostgreSQL 文本，偏移只到小时
        recent.astimezone(cet).strftime("%Y-%m-%d %H:%M:%S") + "+01:00",
        recent.astimezone(cest).isoformat(),  # Python isoformat，日期与时间之间是 T
        fresh.astimezone(cest).strftime("%Y-%m-%d %H:%M:%S") + "+02",  # 墙钟当 UTC 会落到「未来」
        stale.astimezone(cest).strftime("%Y-%m-%d %H:%M:%S") + "+02",  # 墙钟当 UTC 会被算进近 24 小时
    ]
    pool = await create_sqlite_pool(str(tmp_path / "dashboard-tz.db"))
    try:
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        for i, created_at in enumerate(created, start=1):
            await pool.execute(
                """
                INSERT INTO public.article (tid, source, title, magnet, detail_url, section, created_at)
                VALUES ($1, 'sehuatang', $2, '', $3, '亚洲有码', $4)
                """,
                i,
                f"row {i}",
                f"https://example.test/t/{i}",
                created_at,
            )

        async def _get_pool(_request: Any) -> Any:
            return pool

        ctx = CrawlerHandlerContext(
            request=SimpleNamespace(),
            get_pool=_get_pool,
            resp_ok=lambda data=None, **kw: {"ok": True, "data": data, "meta": kw},
            resp_err=lambda *a, **kw: {"ok": False, "error": {"args": a, **kw}},
        )
        day = (await CrawlerDashboardService(ctx).task_dashboard(range="day"))["data"]
    finally:
        await pool.close()

    expected = [0] * 24
    expected[recent.hour] += 4
    expected[fresh.hour] += 1
    assert day["rhythm"] == expected
    assert day["daily"][-1]["total"] == 5
    assert day["daily"][-2]["total"] == 1
