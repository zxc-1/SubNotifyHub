"""「立即运行」不能和同一计划正在跑的 run 叠在一起抓站。

定时 run 建立前会看该计划有没有 running 的 run，手动这条路原来不看：定时 run 还在抓时点「立即运行」，
两个 run 同时抓同一批版块、读写同一个 stop_tid 游标。现在手动建 run 前先查有没有还在跑的 run，
并且两条路共用一把建 run 的锁，查和建之间不会被另一边插进来。

上一次立即运行也算：采集服务开着时，立即运行跑完自己那段就返回，剩下的作业还在后台 worker 手里
（12-05 验证环境实测，一轮又在后台跑了 16 分钟）。这时再点一次，原来会另起一轮一起抓同一批版块。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI

from core.task_registry import TaskRegistry
from crawler import runtime as crawler_runtime
from crawler import service as crawler_service_mod
from crawler.db.sqlite import create_sqlite_pool, run_ddl
from crawler.runs import store as run_store
from crawler.scheduler import planner

pytestmark = pytest.mark.asyncio

_PLAN = {"id": "p1", "name": "计划一", "sources": ["sehuatang"], "sections": {"sehuatang": ["高清中文字幕"]}, "cron_expr": "*/5 * * * *"}


async def _pool(tmp_path: Path):
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    await pool.execute("INSERT INTO crawler.crawler_plans (id, name) VALUES ('p1', '计划一'), ('p2', '计划二')")
    return pool


async def _run(pool, *, trigger: str, plan_id: str = "p1", age_s: int = 0) -> str:
    run_id = str(uuid.uuid4())
    await pool.execute(
        "INSERT INTO crawler.crawler_runs (id, plan_id, plan_name_snapshot, trigger, status, started_at, updated_at) "
        "VALUES ($1, $2, '计划', $3, 'running', datetime('now', $4), datetime('now', $4))",
        run_id,
        plan_id,
        trigger,
        f"-{age_s} seconds",
    )
    return run_id


async def _job(pool, run_id: str, *, status: str, plan_id: str = "p1", hb_age_s: int | None = None) -> None:
    job_id = str(uuid.uuid4())
    heartbeat = f"datetime('now', '-{hb_age_s} seconds')" if hb_age_s is not None else "NULL"
    await pool.execute(
        "INSERT INTO crawler.crawler_jobs (id, queue, source, kind, run_id, plan_id, dedup_key, status, heartbeat_at) "
        f"VALUES ($1, 'http', 'sehuatang', 'discover', $2, $3, $1, $4, {heartbeat})",
        job_id,
        run_id,
        plan_id,
        status,
    )


async def _runs(pool) -> list[tuple[str, str]]:
    rows = await pool.fetchall("SELECT trigger, status FROM crawler.crawler_runs ORDER BY trigger")
    return [(str(r["trigger"]), str(r["status"])) for r in rows]


# (说明, trigger, run 多久没更新, 作业 [(status, 心跳多少秒前)], worker 在跑, 算不算还在跑)
_LIVENESS = [
    ("cron-pending-workers-on", "cron", 3600, [("pending", None)], True, True),
    ("startup-pending-workers-on", "startup", 3600, [("pending", None)], True, True),
    ("cron-running-stale-reaper-requeues", "cron", 3600, [("running", 3600)], True, True),
    ("cron-just-created-not-planned-yet", "cron", 5, [], True, True),
    ("cron-orphan-without-jobs", "cron", 3600, [], True, False),
    ("cron-jobs-finished-not-closed", "cron", 3600, [("done", None), ("failed", None)], True, False),
    ("crawler-stopped-pending-never-picked", "cron", 3600, [("pending", None)], False, False),
    ("crawler-stopped-leftover-without-jobs", "cron", 5, [], False, False),
    ("crawler-stopped-job-still-heartbeating", "cron", 3600, [("running", 10)], False, True),
    ("crawler-stopped-job-heartbeat-stale", "cron", 3600, [("running", 3600)], False, False),
    # 上一次立即运行跑完自己那段就返回了，剩下的作业在后台 worker 手里：这一轮还在抓
    ("manual-tail-in-workers", "manual", 5, [("pending", None), ("running", 10)], True, True),
    ("manual-tail-requeued-by-reaper", "manual", 3600, [("running", 3600)], True, True),
    ("manual-tail-job-heartbeating-crawler-stopped", "manual", 3600, [("running", 10)], False, True),
    ("manual-tail-pending-crawler-stopped", "manual", 3600, [("pending", None)], False, False),
    # 立即运行在排队锁里建 run、规划完作业才放锁，别人看到的没有作业的手动 run 只会是规划出错留下的
    ("manual-failed-before-planning", "manual", 5, [], True, False),
    ("manual-jobs-finished-not-closed", "manual", 3600, [("done", None), ("failed", None)], True, False),
]


@pytest.mark.parametrize(("case", "trigger", "age_s", "jobs", "workers_active", "live"), _LIVENESS, ids=[c[0] for c in _LIVENESS])
async def test_live_run_matrix(tmp_path: Path, case: str, trigger: str, age_s: int, jobs: list, workers_active: bool, live: bool) -> None:
    del case
    pool = await _pool(tmp_path)
    run_id = await _run(pool, trigger=trigger, age_s=age_s)
    for status, hb_age_s in jobs:
        await _job(pool, run_id, status=status, hb_age_s=hb_age_s)

    found = await run_store.find_live_run(pool, plan_id="p1", workers_active=workers_active, stale_after_s=180)

    assert (found is not None) is live
    if live:
        assert found == {"id": run_id, "trigger": trigger, "started_at": found["started_at"]}


async def test_live_run_of_another_plan_does_not_count(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    other = await _run(pool, trigger="cron", plan_id="p2")
    await _job(pool, other, status="pending", plan_id="p2")
    other_manual = await _run(pool, trigger="manual", plan_id="p2")
    await _job(pool, other_manual, status="running", plan_id="p2", hb_age_s=1)

    assert await run_store.find_live_run(pool, plan_id="p1", workers_active=True, stale_after_s=180) is None


def _wire_runtime(monkeypatch: pytest.MonkeyPatch, pool, *, crawler_enabled: bool = True) -> None:
    async def _ensure_pool(_app_state: Any = None):
        return pool

    async def _get_plan(_pool, *, plan_id: str):
        return {**_PLAN, "id": plan_id}

    async def _no_jobs(_pool, *, plan, run_id):  # noqa: ANN001
        return 0

    async def _never_crawl(*_args: Any, **_kwargs: Any):
        raise AssertionError("测试里不该真的抓站")

    monkeypatch.setattr(crawler_runtime, "load_crawler_config", lambda: SimpleNamespace(enabled=crawler_enabled, job_stale_timeout_s=180))
    monkeypatch.setattr(crawler_runtime, "ensure_pool", _ensure_pool)
    monkeypatch.setattr(crawler_runtime, "get_plan", _get_plan)
    monkeypatch.setattr(crawler_runtime, "_build_ctx", lambda _cfg: {})
    monkeypatch.setattr(crawler_runtime, "plan_tick", _no_jobs)
    monkeypatch.setattr(crawler_runtime, "run_job", _never_crawl)


async def test_run_now_is_refused_while_scheduled_run_is_still_crawling(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    cron_run = await _run(pool, trigger="cron")
    await _job(pool, cron_run, status="pending")
    _wire_runtime(monkeypatch, pool)
    state = SimpleNamespace(crawler_workers_running=True)

    with pytest.raises(crawler_runtime.PlanRunBusyError) as exc_info:
        await crawler_runtime.run_plan_once(state, plan_id="p1")

    assert exc_info.value.run_id == cron_run
    assert exc_info.value.trigger == "cron"
    assert await _runs(pool) == [("cron", "running")]
    assert crawler_runtime.manual_runs_waiting(state) == 0
    # 被拒后排队锁已放开，下一次手动运行照常排上
    gate = crawler_runtime._manual_run_gate()
    assert not gate.lock.locked()


# 采集关着（或这个进程没起 worker）时，定时 run 剩下的排队作业没人会去跑，不能把「立即运行」永远挡住
@pytest.mark.parametrize(("workers_flag", "crawler_enabled"), [(True, False), (False, True)], ids=["crawler-disabled", "workers-not-started"])
async def test_run_now_proceeds_past_scheduled_leftover_nobody_will_pick(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, workers_flag: bool, crawler_enabled: bool
) -> None:
    pool = await _pool(tmp_path)
    cron_run = await _run(pool, trigger="cron", age_s=3600)
    await _job(pool, cron_run, status="pending")
    _wire_runtime(monkeypatch, pool, crawler_enabled=crawler_enabled)
    state = SimpleNamespace(crawler_workers_running=workers_flag)

    result = await crawler_runtime.run_plan_once(state, plan_id="p1")

    assert result["run_id"] and result["run_id"] != cron_run
    assert result["stop_reason"] == "queue_empty"
    assert await _runs(pool) == [("cron", "running"), ("manual", "success")]


def _wire_tail_left_in_workers(monkeypatch: pytest.MonkeyPatch, pool) -> None:
    """每一轮规划出 2 个作业：一个立即执行自己跑，另一个当作后台 worker 已经领走（心跳新鲜）。"""
    _wire_runtime(monkeypatch, pool)

    async def _plan_tick(_pool, *, plan, run_id):  # noqa: ANN001
        await _job(pool, run_id, status="pending")
        await _job(pool, run_id, status="running", hb_age_s=1)
        return 2

    async def _run_job(_pool, _job, _ctx):  # noqa: ANN001
        return {"saved": 3}

    monkeypatch.setattr(crawler_runtime, "plan_tick", _plan_tick)
    monkeypatch.setattr(crawler_runtime, "run_job", _run_job)


async def test_run_now_is_refused_while_the_previous_run_now_is_still_crawling_in_background(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    _wire_tail_left_in_workers(monkeypatch, pool)
    state = SimpleNamespace(crawler_workers_running=True)
    first = await crawler_runtime.run_plan_once(state, plan_id="p1")
    assert first["run_status"] == "running"

    with pytest.raises(crawler_runtime.PlanRunBusyError) as exc_info:
        await crawler_runtime.run_plan_once(state, plan_id="p1")

    busy = exc_info.value
    assert (busy.run_id, busy.trigger, busy.retry_jobs) == (first["run_id"], "manual", 0)
    assert busy.user_message() == "该计划的上一轮立即运行还在后台抓取，本次立即运行没有启动（不会重复抓取）"
    assert "定时" not in str(busy)
    assert await _runs(pool) == [("manual", "running")]
    assert not crawler_runtime._manual_run_gate().lock.locked()


async def test_run_now_starts_again_once_the_previous_run_nows_tail_is_done(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    _wire_tail_left_in_workers(monkeypatch, pool)
    state = SimpleNamespace(crawler_workers_running=True)
    first = await crawler_runtime.run_plan_once(state, plan_id="p1")
    # 后台 worker 把剩下的那个作业跑完
    await pool.execute("UPDATE crawler.crawler_jobs SET status='done' WHERE run_id=$1 AND status='running'", first["run_id"])

    second = await crawler_runtime.run_plan_once(state, plan_id="p1")

    assert second["run_id"] and second["run_id"] != first["run_id"]
    assert [trigger for trigger, _status in await _runs(pool)] == ["manual", "manual"]


async def test_run_now_pulls_the_previous_run_nows_retries_forward(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    manual_run = await _run(pool, trigger="manual")
    await _retry_job(pool, manual_run, attempt=6, failed_s_ago=600, retry_in_s=40)

    busy = await _run_now_busy(pool, monkeypatch)

    assert (busy.run_id, busy.trigger, busy.retry_jobs, busy.expedited_jobs, busy.retry_in_s) == (manual_run, "manual", 1, 1, 0)
    assert busy.user_message() == "该计划的上一轮立即运行有 1 个页面抓失败在等重试，已改为马上重试；本次立即运行没有另起一轮（不会重复抓取）"
    assert await _runs(pool) == [("manual", "running")]


async def test_run_now_proceeds_past_a_run_now_that_failed_before_planning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    leftover = await _run(pool, trigger="manual")  # 刚建好、一个作业都没有：上一次规划时出错留下的
    _wire_runtime(monkeypatch, pool)

    result = await crawler_runtime.run_plan_once(SimpleNamespace(crawler_workers_running=True), plan_id="p1")

    assert result["run_id"] and result["run_id"] != leftover
    assert sorted(await _runs(pool)) == [("manual", "running"), ("manual", "success")]


# ---------------------------------------------------------------------------
# 定时 run 只在等重试（作业抓失败、正在退避）时并没有在抓。立即运行不另起 run，把这些作业的重试提前，
# 但不早于「最近一次失败 + 熔断冷却」：冷却期内网关直接按 circuit_open 失败，提前了只会白烧一次重试。
# ---------------------------------------------------------------------------


async def _retry_job(pool, run_id: str, *, attempt: int, failed_s_ago: int, retry_in_s: int) -> str:
    job_id = str(uuid.uuid4())
    await pool.execute(
        "INSERT INTO crawler.crawler_jobs (id, queue, source, kind, run_id, plan_id, dedup_key, status, attempt, run_after, updated_at, last_error) "
        "VALUES ($1, 'http', 'sehuatang', 'discover', $2, 'p1', $1, 'pending', $3, datetime('now', $4), datetime('now', $5), 'timeout')",
        job_id,
        run_id,
        attempt,
        f"+{retry_in_s} seconds",
        f"-{failed_s_ago} seconds",
    )
    return job_id


async def _job_state(pool, job_id: str) -> dict[str, Any]:
    row = await pool.fetchone(
        "SELECT status, attempt, CAST(ROUND((julianday(run_after) - julianday('now')) * 86400) AS INTEGER) AS due_in_s, "
        "CAST(ROUND((julianday('now') - julianday(updated_at)) * 86400) AS INTEGER) AS updated_s_ago FROM crawler.crawler_jobs WHERE id=$1",
        job_id,
    )
    return dict(row)


async def _run_now_busy(pool, monkeypatch: pytest.MonkeyPatch) -> crawler_runtime.PlanRunBusyError:
    _wire_runtime(monkeypatch, pool)
    with pytest.raises(crawler_runtime.PlanRunBusyError) as exc_info:
        await crawler_runtime.run_plan_once(SimpleNamespace(crawler_workers_running=True), plan_id="p1")
    return exc_info.value


async def test_run_now_pulls_scheduled_retries_forward_instead_of_waiting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 第 6 次失败退避 640 秒：上次失败已过了熔断冷却，点立即运行就该马上重试
    pool = await _pool(tmp_path)
    cron_run = await _run(pool, trigger="cron")
    job = await _retry_job(pool, cron_run, attempt=6, failed_s_ago=600, retry_in_s=40)
    late = await _retry_job(pool, cron_run, attempt=6, failed_s_ago=600, retry_in_s=1200)

    busy = await _run_now_busy(pool, monkeypatch)

    assert (busy.run_id, busy.retry_jobs, busy.expedited_jobs, busy.retry_in_s) == (cron_run, 2, 2, 0)
    for job_id in (job, late):
        state = await _job_state(pool, job_id)
        assert state["due_in_s"] <= 0
        # 重试次数不变；「最近一次失败」的时间也不改，连点不会把冷却下限往后推
        assert (state["status"], state["attempt"]) == ("pending", 6)
        assert state["updated_s_ago"] >= 599
    assert await _runs(pool) == [("cron", "running")]


async def test_run_now_waits_out_the_circuit_cooldown_after_a_fresh_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    cron_run = await _run(pool, trigger="cron")
    job = await _retry_job(pool, cron_run, attempt=6, failed_s_ago=30, retry_in_s=610)

    busy = await _run_now_busy(pool, monkeypatch)

    expected = run_store.RETRY_COOLDOWN_FLOOR_S - 30
    assert (busy.retry_jobs, busy.expedited_jobs) == (1, 1)
    assert abs(busy.retry_in_s - expected) <= 3
    assert abs((await _job_state(pool, job))["due_in_s"] - expected) <= 3


async def test_run_now_never_pushes_a_sooner_retry_later(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    cron_run = await _run(pool, trigger="cron")
    job = await _retry_job(pool, cron_run, attempt=2, failed_s_ago=10, retry_in_s=30)

    busy = await _run_now_busy(pool, monkeypatch)

    assert (busy.retry_jobs, busy.expedited_jobs) == (1, 0)
    assert abs(busy.retry_in_s - 30) <= 3
    assert abs((await _job_state(pool, job))["due_in_s"] - 30) <= 3


@pytest.mark.parametrize(("status", "hb_age_s"), [("running", 10), ("pending", None)], ids=["job-running", "job-ready"])
async def test_run_now_leaves_backoff_alone_while_the_scheduled_run_is_really_crawling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: str, hb_age_s: int | None
) -> None:
    pool = await _pool(tmp_path)
    cron_run = await _run(pool, trigger="cron")
    await _job(pool, cron_run, status=status, hb_age_s=hb_age_s)
    waiting = await _retry_job(pool, cron_run, attempt=6, failed_s_ago=600, retry_in_s=1200)

    busy = await _run_now_busy(pool, monkeypatch)

    assert (busy.retry_jobs, busy.expedited_jobs, busy.retry_in_s) == (0, 0, None)
    assert abs((await _job_state(pool, waiting))["due_in_s"] - 1200) <= 3


async def test_scheduler_rechecks_under_lock_and_skips_when_run_now_got_there_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    prechecked = asyncio.Event()
    real_has_running_run = planner.has_running_run

    async def _has_running_run(pool_, *, plan_id: str) -> bool:
        found = await real_has_running_run(pool_, plan_id=plan_id)
        prechecked.set()
        return found

    monkeypatch.setattr(planner, "has_running_run", _has_running_run)
    now = datetime.now(timezone.utc)

    async with run_store.run_creation_lock():
        task = asyncio.create_task(planner._process_due_plan(pool, plan=dict(_PLAN), now=now, trigger="cron", force_all=False))
        await asyncio.wait_for(prechecked.wait(), timeout=5)
        # 定时这边查过「没有在跑的」、正等着建 run；这时「立即运行」先建好了
        await _run(pool, trigger="manual")
    await asyncio.wait_for(task, timeout=5)

    assert await _runs(pool) == [("manual", "running")]


async def test_run_now_rechecks_under_lock_and_backs_off_when_scheduler_got_there_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pool = await _pool(tmp_path)
    _wire_runtime(monkeypatch, pool)
    state = SimpleNamespace(crawler_workers_running=True)

    async with run_store.run_creation_lock():
        task = asyncio.create_task(crawler_runtime.run_plan_once(state, plan_id="p1"))
        await asyncio.sleep(0.05)
        # 「立即运行」正等着建 run；这时定时 run 先建好、还没来得及规划作业
        await _run(pool, trigger="cron")
    with pytest.raises(crawler_runtime.PlanRunBusyError):
        await asyncio.wait_for(task, timeout=5)

    assert await _runs(pool) == [("cron", "running")]


async def test_crawler_service_reports_queue_workers_while_its_loops_run(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Registry(TaskRegistry):
        async def create_task(self, coro, *, name: str | None = None):  # type: ignore[override]
            del name
            coro.close()
            done: asyncio.Future = asyncio.get_running_loop().create_future()
            done.set_result(None)
            return done

    app = FastAPI()
    service = crawler_service_mod.CrawlerService(app=app, registry=_Registry())
    cfg = SimpleNamespace(http_concurrency=1, offline_concurrency=1, poll_interval_ms=100)
    assert getattr(app.state, "crawler_workers_running", False) is False

    await service._start_background_loops(object(), cfg, {})
    assert app.state.crawler_workers_running is True

    await service.stop()
    assert app.state.crawler_workers_running is False
