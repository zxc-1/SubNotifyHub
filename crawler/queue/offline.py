from __future__ import annotations

from typing import Optional

from core.logging import get_biz_logger
from crawler.db.sqlite import SQLitePool

biz = get_biz_logger(__name__)

PICK_OFFLINE_SQL = """
UPDATE crawler.crawler_offline_tasks
SET status='running',
    locked_at=now(),
    lock_owner=$1,
    updated_at=now()
WHERE id = (
    SELECT id
    FROM crawler.crawler_offline_tasks
    WHERE status='pending'
      AND run_after <= now()
    ORDER BY run_after ASC, created_at ASC
    LIMIT 1
)
AND status='pending'
RETURNING *
"""


async def pick_one_offline_task(pool: SQLitePool, worker_id: str) -> Optional[dict]:
    row = await pool.fetchone_optional(PICK_OFFLINE_SQL, worker_id)
    return row


async def mark_offline_success(pool: SQLitePool, task_id: str) -> None:
    await pool.execute(
        "UPDATE crawler.crawler_offline_tasks SET status='success', updated_at=now() WHERE id=$1",
        task_id,
    )


async def mark_offline_failed(pool: SQLitePool, task_id: str, *, error: str, next_run_after_sec: int, attempt_inc: int = 1) -> None:
    await pool.execute(
        """
        UPDATE crawler.crawler_offline_tasks
        SET status='pending',
            attempt=attempt+$2,
            run_after=now()+make_interval(secs => $3),
            last_error=$4,
            updated_at=now()
        WHERE id=$1
        """,
        task_id,
        attempt_inc,
        int(next_run_after_sec),
        error[:2000],
    )
