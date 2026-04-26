from __future__ import annotations

import json
from typing import Any, Optional

from core.logging import get_biz_logger
from crawler.db.sqlite import SQLitePool
from crawler.models.types import CrawlJob

biz = get_biz_logger(__name__)


def _safe_params(v: Any) -> dict[str, Any]:
    """Normalize job.params to a dict.

    Root-cause fix for: `dictionary update sequence element #0 has length 1; 2 is required`
    which happens when params is stored as list/str/etc.
    """
    if v is None:
        return {}
    if isinstance(v, dict):
        return v
    # driver may return JSON as str in edge cases; try JSON parse
    if isinstance(v, (str, bytes)):
        try:
            s = v.decode("utf-8") if isinstance(v, bytes) else v
            s = (s or "").strip()
            if not s:
                return {}
            obj = json.loads(s)
            if isinstance(obj, dict):
                return obj
            return {"_raw": obj}
        except Exception:
            biz.warn_once(
                "⚠️ 已忽略异常并继续执行：_safe_params 内部发生异常，已降级继续（不影响主流程）。"
                "建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
                key="ignored:_safe_params",
                site="_safe_params",
                exc_info=True,
            )
            return {"_raw": str(v)}
    # list/tuple -> wrap
    if isinstance(v, (list, tuple)):
        return {"_raw": list(v)}
    return {"_raw": str(v)}


PICK_JOB_SQL = """
UPDATE crawler.crawler_jobs
SET status='running',
    locked_at=now(),
    heartbeat_at=now(),
    lock_owner=$2,
    updated_at=now()
WHERE id = (
    SELECT id
    FROM crawler.crawler_jobs
    WHERE status='pending'
      AND run_after <= now()
      AND queue = $1
    ORDER BY run_after ASC, created_at ASC
    LIMIT 1
)
AND status='pending'
RETURNING *;
"""


async def pick_one_job(pool: SQLitePool, queue: str, worker_id: str) -> Optional[CrawlJob]:
    row = await pool.fetchrow(PICK_JOB_SQL, queue, worker_id)
    if not row:
        return None
    return CrawlJob(
        id=str(row.get("id")),
        queue=row.get("queue"),
        source=row.get("source"),
        kind=row.get("kind"),
        params=_safe_params(row.get("params")),
        attempt=int(row.get("attempt") or 0),
        plan_id=str(row.get("plan_id") or ""),
        run_id=str(row.get("run_id") or ""),
        plan_name_snapshot=str(row.get("plan_name_snapshot") or ""),
    )


PICK_JOB_FOR_RUN_SQL = """
UPDATE crawler.crawler_jobs
SET status='running',
    locked_at=now(),
    heartbeat_at=now(),
    lock_owner=$2,
    updated_at=now()
WHERE id = (
    SELECT id
    FROM crawler.crawler_jobs
    WHERE status='pending'
      AND run_after <= now()
      AND queue = $1
      AND run_id = $3::uuid
    ORDER BY run_after ASC, created_at ASC
    LIMIT 1
)
AND status='pending'
RETURNING *;
"""


async def pick_one_job_for_run(pool: SQLitePool, *, queue: str, worker_id: str, run_id: str) -> Optional[CrawlJob]:
    """Pick one pending job for a specific run (manual run_once uses this)."""
    row = await pool.fetchrow(PICK_JOB_FOR_RUN_SQL, queue, worker_id, run_id)
    if not row:
        return None
    return CrawlJob(
        id=str(row.get("id")),
        queue=row.get("queue"),
        source=row.get("source"),
        kind=row.get("kind"),
        params=_safe_params(row.get("params")),
        attempt=int(row.get("attempt") or 0),
        plan_id=str(row.get("plan_id") or ""),
        run_id=str(row.get("run_id") or ""),
        plan_name_snapshot=str(row.get("plan_name_snapshot") or ""),
    )


async def mark_done(pool: SQLitePool, job_id: str, result: Any) -> None:
    sql = """
    UPDATE crawler.crawler_jobs
    SET status='done',
        updated_at=now(),
        last_error=NULL,
        progress_done=progress_total,
        locked_at=NULL,
        lock_owner=NULL,
        heartbeat_at=NULL,
        meta=json_set(
              json_patch(COALESCE(meta,'{}'), json_object('result', json(COALESCE($2, '{}')))),
              '$.done_at',
              CURRENT_TIMESTAMP
            )
    WHERE id=$1;
    """
    await pool.execute(sql, job_id, result)


async def mark_heartbeat(
    pool: SQLitePool,
    job_id: str,
    *,
    progress_done: int | None = None,
    progress_total: int | None = None,
) -> None:
    """Refresh heartbeat for a running job.

    This prevents "stuck running" tasks when a worker is still alive but the
    job takes longer than the reaper threshold.
    """

    sql = """
    UPDATE crawler.crawler_jobs
    SET heartbeat_at=now(),
        updated_at=now(),
        progress_done=COALESCE($2, progress_done),
        progress_total=COALESCE($3, progress_total)
    WHERE id=$1 AND status='running';
    """
    await pool.execute(sql, job_id, progress_done, progress_total)


async def mark_failed(
    pool: SQLitePool,
    job_id: str,
    *,
    attempt: int,
    next_delay_sec: int,
    error: str,
    error_code: str | None = None,
    error_category: str | None = None,
    error_class: str | None = None,
    handling_semantics: str | None = None,
    failure_stage: str | None = None,
) -> None:
    detail = str(error)[:4000]
    runtime_bits = [
        f"error_code={error_code}" if error_code else "",
        f"error_category={error_category}" if error_category else "",
        f"error_class={error_class}" if error_class else "",
        f"handling_semantics={handling_semantics}" if handling_semantics else "",
        f"failure_stage={failure_stage}" if failure_stage else "",
    ]
    runtime_tail = " ".join(bit for bit in runtime_bits if bit)
    if runtime_tail:
        detail = f"{detail} | {runtime_tail}"[:4000]

    sql = """
    UPDATE crawler.crawler_jobs
    SET attempt=attempt+1,
        status=CASE WHEN (attempt+1) >= max_attempt THEN 'failed' ELSE 'pending' END,
        run_after=CASE WHEN (attempt+1) >= max_attempt THEN run_after ELSE now() + make_interval(secs => $2) END,
        locked_at=NULL,
        lock_owner=NULL,
        heartbeat_at=NULL,
        updated_at=now(),
        last_error=$3
    WHERE id=$1;
    """
    await pool.execute(sql, job_id, int(next_delay_sec), detail)
