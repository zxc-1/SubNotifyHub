from __future__ import annotations

import asyncio

from core.logging import get_biz_logger
from crawler.config import load_crawler_config
from crawler.db.sqlite import SQLitePool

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
    RETURNING id, queue, source, kind, attempt, max_attempt;
    """

    rows = await pool.fetchall(sql, int(stale_after_s), int(reschedule_delay_s))
    return rows or []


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
