from __future__ import annotations

import asyncio
from pathlib import Path

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from crawler.queue.jobs import pick_one_job

REPO_ROOT = Path(__file__).resolve().parents[2]
DDL_PATH = REPO_ROOT / "crawler" / "db" / "ddl_sqlite.sql"


async def _seed_jobs(pool, total: int) -> None:
    async with pool.pool.acquire() as conn:
        async with conn.transaction():
            for i in range(total):
                job_id = f"job-{i:04d}"
                await conn.execute(
                    """
                    INSERT INTO crawler.crawler_jobs (
                      id, queue, source, kind, params,
                      plan_id, run_id, plan_name_snapshot, dedup_key,
                      status, run_after
                    )
                    VALUES (
                      $1, 'http', 'sehuatang', 'detail', $2,
                      'plan-1', 'run-1', 'default', $3,
                      'pending', CURRENT_TIMESTAMP
                    )
                    """,
                    job_id,
                    {"seed": i},
                    f"dedup-{job_id}",
                )


async def _claim_worker(pool, worker_id: str) -> list[str]:
    claimed: list[str] = []
    empty_rounds = 0
    while empty_rounds < 3:
        job = await pick_one_job(pool, "http", worker_id)
        if not job:
            empty_rounds += 1
            await asyncio.sleep(0.001)
            continue
        empty_rounds = 0
        claimed.append(job.id)
        await asyncio.sleep(0)
    return claimed


async def _run_case(tmp_dir: Path) -> None:
    db_path = tmp_dir / "crawler.db"
    pool = await create_sqlite_pool(str(db_path))
    await run_ddl(pool, DDL_PATH)

    total_jobs = 120
    await _seed_jobs(pool, total_jobs)

    worker_results = await asyncio.gather(
        _claim_worker(pool, "w-1"),
        _claim_worker(pool, "w-2"),
        _claim_worker(pool, "w-3"),
    )
    claimed = [job_id for part in worker_results for job_id in part]

    assert len(claimed) == total_jobs
    assert len(set(claimed)) == total_jobs

    pending_row = await pool.fetchone("SELECT COUNT(*) AS c FROM crawler.crawler_jobs WHERE status='pending'")
    running_row = await pool.fetchone("SELECT COUNT(*) AS c FROM crawler.crawler_jobs WHERE status='running'")
    assert int(pending_row["c"]) == 0
    assert int(running_row["c"]) == total_jobs

    await pool.close()


def test_sqlite_queue_claims_are_unique_under_concurrency(tmp_path) -> None:
    asyncio.run(_run_case(tmp_path))
