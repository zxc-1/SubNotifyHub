from __future__ import annotations

import asyncio

from core.logging import get_biz_logger
from crawler.config import load_crawler_config
from crawler.db.sqlite import SQLitePool
from crawler.runs.store import try_finalize_run

biz = get_biz_logger(__name__)


async def reap_stale_jobs(
    pool: SQLitePool,
    *,
    stale_after_s: int,
    reschedule_delay_s: int,
) -> list[dict]:
    """Reap crawler.crawler_jobs stuck in 'running' with stale heartbeat."""

    sql = """
    UPDATE crawler.crawler_jobs
    SET attempt=attempt+1,
        status=CASE WHEN (attempt+1) >= max_attempt THEN 'failed' ELSE 'pending' END,
        run_after=CASE WHEN (attempt+1) >= max_attempt THEN run_after ELSE now() + make_interval(secs => $2) END,
        locked_at=NULL,
        lock_owner=NULL,
        heartbeat_at=NULL,
        updated_at=now(),
        last_error=left(coalesce(last_error,'') || ' | reaped_stale_heartbeat', 4000)
    WHERE id IN (
      SELECT id
      FROM crawler.crawler_jobs
      WHERE status='running'
        AND heartbeat_at IS NOT NULL
        AND heartbeat_at < now() - make_interval(secs => $1)
      ORDER BY heartbeat_at ASC
      LIMIT 200
    )
    RETURNING id, queue, source, kind, attempt, max_attempt, run_id;
    """

    rows = await pool.fetchall(sql, int(stale_after_s), int(reschedule_delay_s))
    return rows or []


async def recover_runs(pool: SQLitePool, *, reaped_jobs: list[dict], orphan_after_s: int) -> int:
    """收尾卡在 running 的 run，返回收尾个数。

    - 刚被回收的作业所属的 run：作业被直接判 failed 后不会再有 worker 去收尾它。
    - 超过 orphan_after_s 没更新、也没有未完成作业的 run：作业都结束了却漏了收尾，按作业结果收尾；
      一个作业都没有的，是建了 run 还没规划就崩溃留下的，按中断失败收尾。
    run 只要还有 pending / running 作业，try_finalize_run 不会动它。
    """
    run_ids = {str(job.get("run_id")) for job in reaped_jobs if job.get("run_id")}
    stale = await pool.fetchall(
        """
        SELECT r.id AS id, COUNT(j.id) AS jobs_total
        FROM crawler.crawler_runs r
        LEFT JOIN crawler.crawler_jobs j ON j.run_id = r.id
        WHERE r.status='running'
          AND r.updated_at < now() - make_interval(secs => $1)
          AND NOT EXISTS (
            SELECT 1 FROM crawler.crawler_jobs p
            WHERE p.run_id = r.id AND p.status IN ('pending', 'running')
          )
        GROUP BY r.id
        LIMIT 200
        """,
        int(orphan_after_s),
    )
    no_jobs = {str(row["id"]) for row in stale or [] if int(row.get("jobs_total") or 0) == 0}
    run_ids |= {str(row["id"]) for row in stale or []}
    closed = 0
    for run_id in sorted(run_ids):
        if await try_finalize_run(pool, run_id=run_id, interrupted=run_id in no_jobs):
            closed += 1
    return closed


async def reap_stale_delivery_tasks(
    pool: SQLitePool,
    *,
    stale_after_s: int,
    reschedule_delay_s: int,
) -> list[dict]:
    """Reap crawler.crawler_delivery_tasks stuck in 'running'."""

    sql = """
    UPDATE crawler.crawler_delivery_tasks
    SET attempt=attempt+1,
        status=CASE WHEN (attempt+1) >= max_attempt THEN 'failed' ELSE 'pending' END,
        run_after=CASE WHEN (attempt+1) >= max_attempt THEN run_after ELSE now() + make_interval(secs => $2) END,
        locked_at=NULL,
        lock_owner=NULL,
        updated_at=now(),
        last_error=left(coalesce(last_error,'') || ' | reaped_stale_lock', 4000)
    WHERE id IN (
      SELECT id
      FROM crawler.crawler_delivery_tasks
      WHERE status='running'
        AND locked_at IS NOT NULL
        AND locked_at < now() - make_interval(secs => $1)
      ORDER BY locked_at ASC
      LIMIT 200
    )
    RETURNING id, deliver_to, article_id, article_id::text AS item_id, attempt, max_attempt;
    """

    rows = await pool.fetchall(sql, int(stale_after_s), int(reschedule_delay_s))
    return rows or []


async def reaper_loop(pool: SQLitePool, *, stop_event: asyncio.Event) -> None:
    """Background reaper to recover 'running' tasks after worker crash/hang.

    - Uses crawler.runtime.* config (env + UI overrides).
    - Runs continuously; safe to keep enabled even on small instances.
    """

    while not stop_event.is_set():
        try:
            cfg = load_crawler_config()
            if not cfg.enabled:
                # Crawler is paused; don't touch job states.
                await asyncio.sleep(1.0)
                continue

            stale_jobs = await reap_stale_jobs(
                pool,
                stale_after_s=int(cfg.job_stale_timeout_s),
                reschedule_delay_s=max(10, int(cfg.poll_interval_ms // 1000) + 3),
            )
            closed_runs = await recover_runs(
                pool,
                reaped_jobs=stale_jobs,
                orphan_after_s=max(600, 2 * int(cfg.job_stale_timeout_s)),
            )
            if closed_runs:
                biz.warn(
                    "⚠️ Reaper 收尾了卡在 running 的抓取 run：作业被回收或进程中断，已按作业结果或中断失败收尾。"
                    "建议：频繁出现时检查抓取进程是否被重启、作业心跳是否超时。",
                    数量=closed_runs,
                )
            stale_delivery = await reap_stale_delivery_tasks(
                pool,
                stale_after_s=int(cfg.delivery_stale_timeout_s),
                reschedule_delay_s=max(30, int(cfg.poll_interval_ms // 1000) + 10),
            )

            if stale_jobs:
                biz.warn(
                    "⚠️ Reaper 回收了卡死的NSFW 任务（running 但 heartbeat 超时）。：详情见字段。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    数量=len(stale_jobs),
                    超时秒=int(cfg.job_stale_timeout_s),
                )
            if stale_delivery:
                biz.warn(
                    "⚠️ Reaper 回收了卡死的投递任务（running 但锁超时）。：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    数量=len(stale_delivery),
                    超时秒=int(cfg.delivery_stale_timeout_s),
                )

        except asyncio.CancelledError:
            raise
        except Exception as e:
            biz.warn(
                "⚠️ Reaper 循环执行失败（已忽略，将在下一轮继续）。：详情见字段。",
                建议="若频繁出现请检查 SQLite 连接是否正常、crawler schema 是否存在。",
                exc=e,
            )

        # sleep (hot reload interval)
        try:
            cfg = load_crawler_config()
            interval = max(10, int(getattr(cfg, "reaper_interval_s", 60) or 60))
        except Exception:
            interval = 60
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=float(interval))
        except asyncio.TimeoutError:
            continue
