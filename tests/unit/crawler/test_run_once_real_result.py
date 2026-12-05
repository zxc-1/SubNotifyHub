"""立即运行的结果要反映这一轮 run 的真实状态，不能只算立即执行亲手跑完的那一段。

验证环境 12-05 实测：后台 worker 领走了 8 个作业里的 7 个，立即执行跑完自己那 1 个就以 queue_empty 返回，
TG 报「采集完成 · 新增 1」，这一轮其实 13 秒后才结束；另一轮时间上限先到（stop=budget_time），
剩下的作业在后台又跑了 16 分钟、一共入库 2160 条，消息里还是「新增 1」。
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
from crawler.queue.jobs import mark_done
from crawler.runs import store as run_store

_PLAN = {"id": "p1", "name": "计划一", "sources": ["sehuatang"], "sections": {"sehuatang": ["高清中文字幕"]}}
_WORKERS_ON = SimpleNamespace(crawler_workers_running=True)
_WORKERS_OFF = SimpleNamespace(crawler_workers_running=False)


async def _pool(tmp_path: Path) -> Any:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    await pool.execute("INSERT INTO crawler.crawler_plans (id, name) VALUES ('p1', '计划一')")
    return pool


async def _add_job(pool: Any, run_id: str, *, status: str) -> str:
    """status=running 的作业当作已经被后台 worker 领走（心跳新鲜）。"""
    job_id = str(uuid.uuid4())
    await pool.execute(
        "INSERT INTO crawler.crawler_jobs (id, queue, source, kind, run_id, plan_id, dedup_key, status, lock_owner, heartbeat_at) "
        "VALUES ($1, 'http', 'sehuatang', 'discover', $2, 'p1', $1, $3, CASE WHEN $3 = 'running' THEN 'worker:bg' END, "
        "CASE WHEN $3 = 'running' THEN CURRENT_TIMESTAMP END)",
        job_id,
        run_id,
        status,
    )
    return job_id


async def _running_run(pool: Any) -> str:
    run_id = str(uuid.uuid4())
    await pool.execute(
        "INSERT INTO crawler.crawler_runs (id, plan_id, plan_name_snapshot, trigger, status, started_at) "
        "VALUES ($1, 'p1', '计划一', 'manual', 'running', datetime('now', '-30 seconds'))",
        run_id,
    )
    return run_id


def _wire(monkeypatch: pytest.MonkeyPatch, pool: Any, *, jobs: list[str], saved_per_job: int, crawler_enabled: bool = True) -> list[str]:
    """plan_tick 按 jobs 建作业（running 的算后台 worker 已领走）；run_job 不抓站，每个作业入库 saved_per_job 条。"""
    picked: list[str] = []

    async def _ensure_pool(_app_state: Any = None) -> Any:
        return pool

    async def _get_plan(_pool: Any, *, plan_id: str) -> dict[str, Any]:
        return {**_PLAN, "id": plan_id}

    async def _plan_tick(_pool: Any, *, plan: dict[str, Any], run_id: str) -> int:
        for status in jobs:
            await _add_job(pool, run_id, status=status)
        return len(jobs)

    async def _run_job(_pool: Any, job: Any, _ctx: Any) -> dict[str, Any]:
        picked.append(str(job.id))
        return {"saved": saved_per_job}

    monkeypatch.setattr(crawler_runtime, "load_crawler_config", lambda: SimpleNamespace(enabled=crawler_enabled, job_stale_timeout_s=180))
    monkeypatch.setattr(crawler_runtime, "ensure_pool", _ensure_pool)
    monkeypatch.setattr(crawler_runtime, "get_plan", _get_plan)
    monkeypatch.setattr(crawler_runtime, "_build_ctx", lambda _cfg: {})
    monkeypatch.setattr(crawler_runtime, "plan_tick", _plan_tick)
    monkeypatch.setattr(crawler_runtime, "run_job", _run_job)
    return picked


@pytest.mark.asyncio
async def test_run_once_reports_the_run_is_still_going_while_workers_hold_the_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    picked = _wire(monkeypatch, pool, jobs=["pending", "running", "running"], saved_per_job=4)

    result = await crawler_runtime.run_plan_once(_WORKERS_ON, plan_id="p1")

    # 立即执行只跑到了 1 个作业：另外 2 个在后台 worker 手里，这一轮还没结束
    assert (len(picked), result["processed"], result["stop_reason"]) == (1, 1, "queue_empty")
    assert result["run_status"] == "running"
    # 剩下的作业有后台 worker 接着跑（网页据此提示「还在后台抓取」）
    assert result["workers_active"] is True
    summary = result["run_summary"]
    assert (summary["jobs_total"], summary["jobs_done"], summary["jobs_running"], summary["saved"]) == (3, 1, 2, 4)


@pytest.mark.asyncio
@pytest.mark.parametrize(("state", "crawler_enabled"), [(_WORKERS_OFF, True), (_WORKERS_ON, False)], ids=["workers-not-started", "crawler-disabled"])
async def test_run_once_cut_short_without_workers_says_nobody_runs_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: Any, crawler_enabled: bool
) -> None:
    pool = await _pool(tmp_path)
    _wire(monkeypatch, pool, jobs=["pending", "pending"], saved_per_job=2, crawler_enabled=crawler_enabled)
    monkeypatch.setenv("CRAWLER_RUN_ONCE_MAX_JOBS", "1")

    result = await crawler_runtime.run_plan_once(state, plan_id="p1")

    # 立即执行的作业数上限先到，剩下那个作业排着队、没有 worker 会去领
    assert (result["stop_reason"], result["run_status"], result["workers_active"]) == ("budget_jobs", "running", False)
    assert result["run_summary"]["jobs_pending"] == 1


@pytest.mark.asyncio
async def test_run_once_hitting_its_time_budget_reports_the_run_unfinished(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """run bdaa3f01 那种：第一个作业就把时间上限用完，剩下的作业还在排队，这一轮没跑完。"""
    pool = await _pool(tmp_path)
    picked = _wire(monkeypatch, pool, jobs=["pending", "pending", "pending"], saved_per_job=270)
    # 上限留够建 run、规划作业的时间（CI 慢机器上也到不了），第一个作业跑完时一定超过
    monkeypatch.setenv("CRAWLER_RUN_ONCE_MAX_SECONDS", "0.5")
    slow_run_job = crawler_runtime.run_job

    async def _slow(pool_: Any, job: Any, ctx: Any) -> dict[str, Any]:
        await asyncio.sleep(0.6)
        return await slow_run_job(pool_, job, ctx)

    monkeypatch.setattr(crawler_runtime, "run_job", _slow)

    result = await crawler_runtime.run_plan_once(_WORKERS_ON, plan_id="p1")

    assert (len(picked), result["stop_reason"], result["run_status"]) == (1, "budget_time", "running")
    summary = result["run_summary"]
    assert (summary["jobs_done"], summary["jobs_pending"], summary["saved"]) == (1, 2, 270)


@pytest.mark.asyncio
async def test_run_once_reports_the_finished_run_with_its_saved_items(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    _wire(monkeypatch, pool, jobs=["pending", "pending"], saved_per_job=3)

    result = await crawler_runtime.run_plan_once(_WORKERS_ON, plan_id="p1")

    assert result["run_status"] == "success"
    assert (result["run_summary"]["jobs_done"], result["run_summary"]["saved"]) == (2, 6)
    assert isinstance(result["run_duration_s"], float) and 0 <= result["run_duration_s"] < 60
    run = await run_store.get_run(pool, result["run_id"])
    assert run is not None and run["status"] == "success"


@pytest.mark.asyncio
async def test_wait_for_run_end_waits_for_background_workers_then_reports_the_whole_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    _wire(monkeypatch, pool, jobs=[], saved_per_job=0)
    run_id = await _running_run(pool)
    first = await _add_job(pool, run_id, status="running")
    await mark_done(pool, first, {"saved": 4})
    rest = [await _add_job(pool, run_id, status="running") for _ in range(2)]
    seen: list[dict[str, Any]] = []
    reported = asyncio.Event()

    async def _on_progress(progress: dict[str, Any]) -> None:
        seen.append(progress)
        reported.set()

    waiting = asyncio.create_task(crawler_runtime.wait_for_run_end(_WORKERS_ON, run_id=run_id, on_progress=_on_progress, poll_s=0.02))
    await asyncio.wait_for(reported.wait(), timeout=5)
    assert not waiting.done()
    for job_id in rest:  # 后台 worker 把剩下的跑完
        await mark_done(pool, job_id, {"saved": 5})
    final = await asyncio.wait_for(waiting, timeout=5)

    assert final["wait_result"] == "finished" and final["run_status"] == "success"
    assert (final["run_summary"]["jobs_done"], final["run_summary"]["saved"]) == (3, 14)
    assert seen[0]["run_status"] == "running" and seen[0]["run_summary"]["jobs_running"] == 2
    run = await run_store.get_run(pool, run_id)
    assert run is not None and run["status"] == "success"


@pytest.mark.asyncio
@pytest.mark.parametrize(("state", "crawler_enabled"), [(_WORKERS_OFF, True), (_WORKERS_ON, False)], ids=["workers-not-started", "crawler-disabled"])
async def test_wait_for_run_end_does_not_wait_when_nobody_will_pick_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: Any, crawler_enabled: bool
) -> None:
    pool = await _pool(tmp_path)
    _wire(monkeypatch, pool, jobs=[], saved_per_job=0, crawler_enabled=crawler_enabled)
    run_id = await _running_run(pool)
    await _add_job(pool, run_id, status="pending")
    calls: list[Any] = []

    async def _on_progress(progress: dict[str, Any]) -> None:
        calls.append(progress)

    final = await asyncio.wait_for(crawler_runtime.wait_for_run_end(state, run_id=run_id, on_progress=_on_progress, poll_s=0.02), timeout=5)

    assert (final["wait_result"], final["run_status"], final["run_summary"]["jobs_pending"]) == ("no_workers", "running", 1)
    assert calls == []


@pytest.mark.asyncio
async def test_wait_for_run_end_gives_up_when_the_run_stops_moving(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    _wire(monkeypatch, pool, jobs=[], saved_per_job=0)
    run_id = await _running_run(pool)
    await _add_job(pool, run_id, status="running")

    final = await asyncio.wait_for(crawler_runtime.wait_for_run_end(_WORKERS_ON, run_id=run_id, poll_s=0.02, stall_s=0.2), timeout=5)

    assert (final["wait_result"], final["run_status"]) == ("stalled", "running")


@pytest.mark.asyncio
async def test_wait_for_run_end_reports_a_missing_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    _wire(monkeypatch, pool, jobs=[], saved_per_job=0)

    final = await crawler_runtime.wait_for_run_end(_WORKERS_ON, run_id=str(uuid.uuid4()), poll_s=0.02)

    assert final == {"wait_result": "missing"}


@pytest.mark.asyncio
async def test_wait_for_run_end_keeps_waiting_when_the_progress_callback_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    _wire(monkeypatch, pool, jobs=[], saved_per_job=0)
    run_id = await _running_run(pool)
    job = await _add_job(pool, run_id, status="running")
    calls = 0

    async def _broken(_progress: dict[str, Any]) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            await mark_done(pool, job, {"saved": 1})
        raise RuntimeError("telegram down")

    final = await asyncio.wait_for(crawler_runtime.wait_for_run_end(_WORKERS_ON, run_id=run_id, on_progress=_broken, poll_s=0.02), timeout=5)

    assert final["wait_result"] == "finished" and final["run_summary"]["saved"] == 1
