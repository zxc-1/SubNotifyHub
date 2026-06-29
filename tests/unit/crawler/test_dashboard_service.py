from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from services.crawler.dashboard_service import CrawlerDashboardService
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

    assert "julianday(substr(created_at, 1, 19))" in pool.daily_sql
    assert data["daily"][-2]["by_source"]["sht"] == 3
    assert data["daily"][-2]["total"] == 3
    assert data["daily"][-1]["by_source"]["x1080x"] == 2
    assert data["daily"][-1]["total"] == 2
    assert data["sections"] == [{"name": "亚洲无码", "value": 5}]
