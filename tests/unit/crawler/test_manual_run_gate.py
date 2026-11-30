"""「立即运行」逐个跑，不并发抓站；正在抓取有单独的轻量查询，带上排队个数。

批量运行一次提交全部任务时，后端按到达顺序一个一个跑（每个 run 的预算从轮到它才开始算），
离开页面也照样跑完。任务页「正在抓取」轮询只查 crawler_runs，不再每次重算 41 万行的仪表盘。
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from crawler import runtime as crawler_runtime
from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.dashboard_service import CrawlerDashboardService
from services.crawler.handler_context import CrawlerHandlerContext

pytestmark = pytest.mark.asyncio


async def test_manual_runs_on_one_app_run_one_at_a_time_in_arrival_order(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    release = {pid: asyncio.Event() for pid in ("a", "b", "c")}

    async def _fake_unlocked(app_state: Any, *, plan_id: str) -> dict[str, Any]:  # noqa: ARG001
        order.append(f"start {plan_id}")
        await release[plan_id].wait()
        order.append(f"end {plan_id}")
        return {"run_id": plan_id}

    monkeypatch.setattr(crawler_runtime, "_run_plan_once_unlocked", _fake_unlocked)
    state = SimpleNamespace()
    tasks = [asyncio.create_task(crawler_runtime.run_plan_once(state, plan_id=pid)) for pid in ("a", "b", "c")]
    await asyncio.sleep(0.05)

    assert order == ["start a"]
    assert crawler_runtime.manual_runs_waiting(state) == 2
    release["a"].set()
    await asyncio.sleep(0.05)
    assert order == ["start a", "end a", "start b"]
    assert crawler_runtime.manual_runs_waiting(state) == 1
    release["b"].set()
    release["c"].set()
    assert [t["run_id"] for t in await asyncio.gather(*tasks)] == ["a", "b", "c"]
    assert crawler_runtime.manual_runs_waiting(state) == 0


async def test_failed_manual_run_releases_the_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _boom(app_state: Any, *, plan_id: str) -> dict[str, Any]:  # noqa: ARG001
        if plan_id == "bad":
            raise RuntimeError("boom")
        return {"run_id": plan_id}

    monkeypatch.setattr(crawler_runtime, "_run_plan_once_unlocked", _boom)
    state = SimpleNamespace()
    with pytest.raises(RuntimeError):
        await crawler_runtime.run_plan_once(state, plan_id="bad")

    assert (await asyncio.wait_for(crawler_runtime.run_plan_once(state, plan_id="ok"), timeout=1))["run_id"] == "ok"
    assert crawler_runtime.manual_runs_waiting(state) == 0


async def _pool_with_live_run(tmp_path: Path):
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    await pool.execute("INSERT INTO crawler.crawler_plans (id, name) VALUES ('p1', '计划一')")
    run_id = str(uuid.uuid4())
    await pool.execute(
        "INSERT INTO crawler.crawler_runs (id, plan_id, plan_name_snapshot, status, summary) "
        "VALUES ($1, 'p1', '计划一', 'running', '{\"jobs_total\": 3, \"jobs_pending\": 1, \"jobs_running\": 1}')",
        run_id,
    )
    await pool.execute(
        "INSERT INTO crawler.crawler_jobs (id, queue, source, kind, params, run_id, plan_id, dedup_key, status) "
        "VALUES ('j1', 'http', 'sehuatang', 'discover', '{\"section\": \"高清中文字幕\"}', $1, 'p1', 'j1', 'running')",
        run_id,
    )
    return pool


async def test_task_live_returns_live_run_and_queue_without_dashboard_aggregates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool_with_live_run(tmp_path)
    hold = asyncio.Event()

    async def _held(app_state: Any, *, plan_id: str) -> dict[str, Any]:  # noqa: ARG001
        await hold.wait()
        return {"run_id": plan_id}

    monkeypatch.setattr(crawler_runtime, "_run_plan_once_unlocked", _held)
    runs = [asyncio.create_task(crawler_runtime.run_plan_once(None, plan_id=pid)) for pid in ("a", "b", "c")]
    await asyncio.sleep(0.05)

    async def _get_pool(_request: Any):
        return pool

    ctx = CrawlerHandlerContext(
        request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace())),
        get_pool=_get_pool,
        resp_ok=lambda data=None, **kw: {"ok": True, "data": data},
        resp_err=lambda *a, **kw: {"ok": False},
    )

    data = (await CrawlerDashboardService(ctx).task_live())["data"]
    hold.set()
    await asyncio.gather(*runs)

    assert set(data) == {"live_run", "queued"}
    assert data["queued"] == 2
    assert data["live_run"]["plan_id"] == "p1"
    assert data["live_run"]["section"] == "高清中文字幕"
    assert data["live_run"]["progress_text"] == "1 / 3"


async def test_full_dashboard_still_reports_the_same_live_run(tmp_path: Path) -> None:
    pool = await _pool_with_live_run(tmp_path)

    async def _get_pool(_request: Any):
        return pool

    ctx = CrawlerHandlerContext(
        request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace())),
        get_pool=_get_pool,
        resp_ok=lambda data=None, **kw: {"ok": True, "data": data},
        resp_err=lambda *a, **kw: {"ok": False},
    )
    svc = CrawlerDashboardService(ctx)

    full = (await svc.task_dashboard(range="day"))["data"]["live_run"]
    live = (await svc.task_live())["data"]

    assert full == live["live_run"]
    assert live["queued"] == 0


async def test_task_live_reports_start_time_and_saved_so_far(tmp_path: Path) -> None:
    """正在抓取的 run 带上开始时间和汇总里的已入库 / 失败作业数（每个作业结束时刷新的那份汇总）。"""
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    await pool.execute("INSERT INTO crawler.crawler_plans (id, name) VALUES ('p1', '计划一')")
    await pool.execute(
        "INSERT INTO crawler.crawler_runs (id, plan_id, plan_name_snapshot, status, summary, started_at) "
        "VALUES ($1, 'p1', '计划一', 'running', "
        '\'{"jobs_total": 4, "jobs_pending": 1, "jobs_running": 1, "jobs_failed": 1, "saved": 9}\', '
        "'2026-11-09 08:00:00')",
        str(uuid.uuid4()),
    )

    async def _get_pool(_request: Any):
        return pool

    ctx = CrawlerHandlerContext(
        request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace())),
        get_pool=_get_pool,
        resp_ok=lambda data=None, **kw: {"ok": True, "data": data},
        resp_err=lambda *a, **kw: {"ok": False},
    )

    live = (await CrawlerDashboardService(ctx).task_live())["data"]["live_run"]

    assert live["progress_text"] == "2 / 4"
    assert live["started_ms"] == 1794211200000
    assert live["saved"] == 9
    assert live["jobs_failed"] == 1
    assert live["jobs_running"] == 1
