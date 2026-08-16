from __future__ import annotations

import json
import uuid
from typing import Any

from core.bool_flags import parse_bool_flag
from crawler.db.sqlite import SQLitePool
from services.crawler.delivery_target import DeliveryTarget


async def enqueue_delivery_for_article(
    pool: SQLitePool,
    *,
    article_id: str | int,
    target: DeliveryTarget,
    magnet: str,
    meta: dict[str, Any] | None = None,
    notify_enabled: bool | None = None,
) -> bool:
    """Enqueue a delivery task for an article."""

    magnet = (magnet or "").strip()
    if not magnet:
        raise ValueError("enqueue_delivery_for_article: magnet 为空，无法创建投递任务")

    try:
        article_id_int = int(str(article_id).strip())
    except Exception as exc:
        raise ValueError("enqueue_delivery_for_article: article_id 不是有效整数") from exc

    delivery_meta = dict(meta or {})
    delivery_meta["delivery_contract_version"] = 2
    delivery_meta["delivery_target"] = target.to_payload()
    save_path = str(target.save_path or "")

    sql = """
    INSERT INTO crawler.crawler_delivery_tasks (
        id, article_id, deliver_to, magnet, save_path, directory_cid, target_key, status, meta,
        notify_success, notify_failed
    )
    VALUES ($1,$2,$3,$4,$5,$6,$7,'pending',$8::jsonb,$9,$10)
    ON CONFLICT DO NOTHING
    """

    task_uuid = uuid.uuid4()
    notify_flag = parse_bool_flag(notify_enabled, default=True) if notify_enabled is not None else None
    res = await pool.execute(
        sql,
        task_uuid,
        article_id_int,
        target.provider,
        magnet,
        save_path,
        target.directory_cid,
        target.target_key,
        json.dumps(delivery_meta, ensure_ascii=False),
        notify_flag if notify_flag is not None else False,
        notify_flag if notify_flag is not None else True,
    )
    return str(res).strip().endswith(" 1")


async def enqueue_delivery_for_item(
    pool: SQLitePool,
    *,
    item_id: str,
    target: DeliveryTarget,
    magnet: str,
    meta: dict[str, Any] | None = None,
    notify_enabled: bool | None = None,
) -> bool:
    return await enqueue_delivery_for_article(
        pool,
        article_id=item_id,
        target=target,
        magnet=magnet,
        meta=meta,
        notify_enabled=notify_enabled,
    )


async def retry_delivery_task(pool: SQLitePool, task_id: str) -> None:
    await pool.execute(
        """
        UPDATE crawler.crawler_delivery_tasks
        SET status='pending',
            attempt=0,
            last_error=NULL,
            run_after=now(),
            remote_task_id=NULL,
            remote_status=NULL,
            remote_progress=NULL,
            remote_error_code=NULL,
            remote_error_msg=NULL,
            result_paths=NULL,
            next_poll_at=NULL,
            poll_attempts=0,
            last_polled_at=NULL,
            submitted_at=NULL,
            finished_at=NULL,
            notified_at=NULL,
            updated_at=now()
        WHERE id=$1
        """,
        task_id,
    )


async def retry_failed_tasks(pool: SQLitePool, *, limit: int = 200) -> int:
    limit = max(1, int(limit or 200))
    rows = await pool.fetchall(
        """
        UPDATE crawler.crawler_delivery_tasks
        SET status='pending',
            attempt=0,
            last_error=NULL,
            run_after=now(),
            remote_task_id=NULL,
            remote_status=NULL,
            remote_progress=NULL,
            remote_error_code=NULL,
            remote_error_msg=NULL,
            result_paths=NULL,
            next_poll_at=NULL,
            poll_attempts=0,
            last_polled_at=NULL,
            submitted_at=NULL,
            finished_at=NULL,
            notified_at=NULL,
            updated_at=now()
        WHERE id IN (
            SELECT id
            FROM crawler.crawler_delivery_tasks
            WHERE status='failed'
            ORDER BY updated_at DESC
            LIMIT $1
        )
        RETURNING id
        """,
        limit,
    )
    return len(rows or [])
