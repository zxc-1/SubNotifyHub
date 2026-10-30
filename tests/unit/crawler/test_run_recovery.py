"""卡在 running 的 run 要能收尾：reaper 回收卡死作业后、进程崩溃留下的孤儿 run。

任务页「正在抓取」只看 crawler_runs.status='running'，收不了尾的 run 会让它一直亮着、前端一直轮询。
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from crawler.queue.reaper import reap_stale_jobs, recover_runs

pytestmark = pytest.mark.asyncio


async def _pool(tmp_path: Path):
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
    await pool.execute("INSERT INTO crawler.crawler_plans (id, name) VALUES ('p1', '计划一')")
    return pool


async def _run(pool, *, age_s: int = 0) -> str:
    run_id = str(uuid.uuid4())
    await pool.execute(
        "INSERT INTO crawler.crawler_runs (id, plan_id, plan_name_snapshot, status, started_at, updated_at) "
        "VALUES ($1, 'p1', '计划一', 'running', datetime('now', $2), datetime('now', $2))",
        run_id,
        f"-{age_s} seconds",
    )
    return run_id


async def _job(pool, run_id: str, *, status: str, attempt: int = 0, max_attempt: int = 8, heartbeat_age_s: int | None = None) -> str:
    job_id = str(uuid.uuid4())
    heartbeat = f"datetime('now', '-{heartbeat_age_s} seconds')" if heartbeat_age_s is not None else "NULL"
    await pool.execute(
        "INSERT INTO crawler.crawler_jobs (id, queue, source, kind, run_id, plan_id, dedup_key, status, attempt, max_attempt, heartbeat_at) "
        f"VALUES ($1, 'http', 'sehuatang', 'discover', $2, 'p1', $1, $3, $4, $5, {heartbeat})",
        job_id,
        run_id,
        status,
        attempt,
        max_attempt,
    )
    return job_id


async def _run_row(pool, run_id: str) -> dict:
    row = await pool.fetchone("SELECT status, summary, finished_at FROM crawler.crawler_runs WHERE id=$1", run_id)
    return {"status": row["status"], "summary": json.loads(row["summary"] or "{}"), "finished_at": row["finished_at"]}


async def test_reaped_jobs_report_their_run(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    run_id = await _run(pool)
    await _job(pool, run_id, status="running", attempt=7, max_attempt=8, heartbeat_age_s=3600)

    reaped = await reap_stale_jobs(pool, stale_after_s=300, reschedule_delay_s=10)

    assert [str(r["run_id"]) for r in reaped] == [run_id]


async def test_run_is_closed_when_its_last_job_is_reaped_as_failed(tmp_path: Path) -> None:
    # 作业被 reaper 直接判 failed 后再也不会有 worker 碰它，原来 run 永远停在 running
    pool = await _pool(tmp_path)
    run_id = await _run(pool)
    await _job(pool, run_id, status="done")
    await _job(pool, run_id, status="running", attempt=7, max_attempt=8, heartbeat_age_s=3600)
    reaped = await reap_stale_jobs(pool, stale_after_s=300, reschedule_delay_s=10)

    await recover_runs(pool, reaped_jobs=reaped, orphan_after_s=600)

    row = await _run_row(pool, run_id)
    assert row["status"] == "failed"
    assert row["finished_at"] is not None


async def test_orphan_run_without_jobs_is_marked_interrupted_after_grace(tmp_path: Path) -> None:
    # 建了 run、还没规划出作业就崩溃：没有任何作业会去收尾它
    pool = await _pool(tmp_path)
    orphan = await _run(pool, age_s=3600)
    fresh = await _run(pool, age_s=5)

    await recover_runs(pool, reaped_jobs=[], orphan_after_s=600)

    assert (await _run_row(pool, orphan))["status"] == "failed"
    assert (await _run_row(pool, orphan))["summary"].get("interrupted") is True
    assert (await _run_row(pool, fresh))["status"] == "running"


async def test_stale_run_whose_jobs_all_finished_is_closed_by_their_outcome(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    run_id = await _run(pool, age_s=3600)
    await _job(pool, run_id, status="done")
    await _job(pool, run_id, status="done")

    await recover_runs(pool, reaped_jobs=[], orphan_after_s=600)

    row = await _run_row(pool, run_id)
    assert row["status"] == "success"
    assert row["summary"].get("interrupted") is None
    assert row["summary"]["jobs_done"] == 2


async def test_reaper_loop_recovers_runs_each_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    from types import SimpleNamespace

    from crawler.queue import reaper

    pool = await _pool(tmp_path)
    stop = asyncio.Event()
    calls: list[dict] = []
    cfg = SimpleNamespace(enabled=True, job_stale_timeout_s=900, delivery_stale_timeout_s=900, poll_interval_ms=1000, reaper_interval_s=60)
    monkeypatch.setattr(reaper, "load_crawler_config", lambda: cfg)

    async def _record(pool_, *, reaped_jobs, orphan_after_s):  # noqa: ANN001
        calls.append({"reaped": reaped_jobs, "orphan_after_s": orphan_after_s})
        stop.set()
        return 0

    monkeypatch.setattr(reaper, "recover_runs", _record)
    await asyncio.wait_for(reaper.reaper_loop(pool, stop_event=stop), timeout=5)

    assert calls == [{"reaped": [], "orphan_after_s": 1800}]


async def test_run_with_unfinished_jobs_is_left_running(tmp_path: Path) -> None:
    pool = await _pool(tmp_path)
    run_id = await _run(pool, age_s=3600)
    await _job(pool, run_id, status="pending")

    await recover_runs(pool, reaped_jobs=[], orphan_after_s=600)

    assert (await _run_row(pool, run_id))["status"] == "running"
