from __future__ import annotations

import json
from typing import Any

from core.time_utils import utc_now_iso_z
from crawler.db.sqlite import SQLitePool


def _with_item_alias(row: dict[str, Any]) -> dict[str, Any]:
    article_id = row.get("article_id")
    if article_id is not None and "item_id" not in row:
        row["item_id"] = str(article_id)
    return row


async def pick_one_delivery_task(pool: SQLitePool, *, deliver_to: str, owner: str) -> dict[str, Any] | None:
    sql = """
    UPDATE crawler.crawler_delivery_tasks
    SET status='running', locked_at=now(), lock_owner=$2, updated_at=now()
    WHERE id = (
        SELECT id
        FROM crawler.crawler_delivery_tasks
        WHERE deliver_to=$1 AND status='pending' AND run_after <= now()
        ORDER BY created_at ASC
        LIMIT 1
    )
    AND status='pending'
    RETURNING *
    """
    row = await pool.fetchone_optional(sql, deliver_to, owner)
    return _with_item_alias(dict(row)) if row else None


async def mark_delivery_success(pool: SQLitePool, task_id: str) -> None:
    await pool.execute(
        """
        UPDATE crawler.crawler_delivery_tasks
        SET status='success',
            attempt=0,
            locked_at=NULL,
            lock_owner=NULL,
            last_error=NULL,
            updated_at=now()
        WHERE id=$1
        """,
        task_id,
    )


async def mark_delivery_invalid(pool: SQLitePool, task_id: str, *, error: str) -> None:
    await pool.execute(
        """
        UPDATE crawler.crawler_delivery_tasks
        SET status='failed',
            locked_at=NULL,
            lock_owner=NULL,
            last_error=$2,
            finished_at=now(),
            updated_at=now()
        WHERE id=$1
        """,
        task_id,
        str(error or "invalid_delivery_task"),
    )


async def mark_delivery_submitted(
    pool: SQLitePool,
    *,
    task_id: str,
    remote_kind: str,
    remote_backend: str,
    remote_task_id: str,
    remote_status: str = "pending",
    next_poll_after_sec: int = 5,
) -> None:
    """Mark a delivery task as "submitted" (accepted by external system).

    Important: submitted != success.
    This prevents the submit worker from re-submitting the same task.
    """

    await pool.execute(
        """
        UPDATE crawler.crawler_delivery_tasks
        SET status='submitted',
            locked_at=NULL,
            lock_owner=NULL,
            last_error=NULL,
            submitted_at=COALESCE(submitted_at, now()),
            remote_kind=$2,
            remote_backend=$3,
            remote_task_id=$4,
            remote_status=$5,
            remote_progress=COALESCE(remote_progress, 0),
            next_poll_at=now() + make_interval(secs => $6),
            poll_attempts=0,
            updated_at=now()
        WHERE id=$1
        """,
        task_id,
        str(remote_kind or ""),
        str(remote_backend or ""),
        str(remote_task_id or ""),
        str(remote_status or "pending"),
        int(next_poll_after_sec),
    )


async def pick_tasks_to_poll(pool: SQLitePool, *, deliver_to: str, limit: int = 50) -> list[dict[str, Any]]:
    """Pick submitted tasks that are due for polling.

    This is used by CD2/115 pollers (submitted -> success/failed).
    """
    rows = await pool.fetchall(
        """
        SELECT *
        FROM crawler.crawler_delivery_tasks
        WHERE deliver_to=$1
          AND status='submitted'
          AND remote_task_id IS NOT NULL AND remote_task_id <> ''
          AND COALESCE(next_poll_at, now()) <= now()
        ORDER BY COALESCE(next_poll_at, created_at) ASC
        LIMIT $2
        """,
        str(deliver_to or ""),
        int(limit),
    )
    return [_with_item_alias(dict(r)) for r in rows]


async def cd2_pick_tasks_to_poll(pool: SQLitePool, *, limit: int = 50) -> list[dict[str, Any]]:
    """Pick CD2 submitted tasks that are due for polling."""
    return await pick_tasks_to_poll(pool, deliver_to="cd2", limit=limit)


async def cd2_update_poll_result(
    pool: SQLitePool,
    *,
    task_id: str,
    remote_status: str,
    remote_progress: int | None = None,
    remote_error_code: str | None = None,
    remote_error_msg: str | None = None,
    result_paths: Any | None = None,
    next_poll_after_sec: int | None = None,
    terminal: bool = False,
    remote_name: str | None = None,
) -> bool:
    """Write a poll/webhook result; returns False when the task was already terminal (row untouched).

    Status guard: only non-terminal tasks may change, so a late or repeated callback can neither
    rewrite a finished task nor trigger a second terminal notification.
    remote_name: the name CD2 lists the task under, kept in meta.cd2_name (the task can later vanish from the list).
    """
    # terminal: set status success/failed and finished_at
    sets = [
        "remote_status=$2",
        "last_polled_at=now()",
        "poll_attempts=poll_attempts+1",
        "updated_at=now()",
    ]
    args: list[Any] = [task_id, str(remote_status or "unknown")]
    idx = 3
    if remote_progress is not None:
        sets.append(f"remote_progress=${idx}")
        args.append(int(remote_progress))
        idx += 1
    if remote_error_code is not None:
        sets.append(f"remote_error_code=${idx}")
        args.append(str(remote_error_code))
        idx += 1
    if remote_error_msg is not None:
        sets.append(f"remote_error_msg=${idx}")
        args.append(str(remote_error_msg))
        idx += 1
    if result_paths is not None:
        sets.append(f"result_paths=${idx}::jsonb")
        args.append(json.dumps(result_paths, ensure_ascii=False))
        idx += 1
    if remote_name:
        sets.append(f"meta=json_set(COALESCE(meta, '{{}}'), '$.cd2_name', ${idx})")
        args.append(str(remote_name))
        idx += 1
    if terminal:
        # map remote terminal to local terminal
        if str(remote_status) == "success":
            sets.append("status='success'")
        else:
            sets.append("status='failed'")
        sets.append("finished_at=now()")
        sets.append("next_poll_at=NULL")
    else:
        if next_poll_after_sec is not None:
            sets.append(f"next_poll_at=now() + make_interval(secs => ${idx})")
            args.append(int(next_poll_after_sec))
            idx += 1

    sql = f"UPDATE crawler.crawler_delivery_tasks SET {', '.join(sets)} WHERE id=$1 AND status NOT IN ('success', 'failed')"
    return _updated_any_row(await pool.execute(sql, *args))


def _updated_any_row(result: Any) -> bool:
    # SQLitePool.execute returns "UPDATE <rowcount>"; anything else (test doubles) counts as applied.
    text = str(result or "").strip()
    if not text.upper().startswith("UPDATE "):
        return True
    try:
        return int(text.split()[-1]) > 0
    except ValueError:
        return True


def _delivery_task_dict(task_or_id: str | dict[str, Any]) -> dict[str, Any] | None:
    if task_or_id is None:
        return None
    return {"id": task_or_id} if isinstance(task_or_id, str) else task_or_id


def _delivery_meta(task: dict[str, Any]) -> dict[str, Any]:
    meta = task.get("meta") or {}
    if not isinstance(meta, str):
        return meta if isinstance(meta, dict) else {}
    try:
        loaded = json.loads(meta) or {}
        return loaded if isinstance(loaded, dict) else {}
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}


async def _mark_failed_without_candidates(pool: SQLitePool, *, task_id: str, error: str, next_run_after_sec: int) -> None:
    await pool.execute(
        """
        UPDATE crawler.crawler_delivery_tasks
        SET attempt=attempt+1,
            status=CASE WHEN (attempt+1) >= max_attempt THEN 'failed' ELSE 'pending' END,
            run_after=CASE WHEN (attempt+1) >= max_attempt THEN run_after ELSE now() + make_interval(secs => $3) END,
            locked_at=NULL,
            lock_owner=NULL,
            last_error=$2,
            updated_at=now()
        WHERE id=$1
        """,
        task_id,
        error,
        int(next_run_after_sec),
    )


def _record_candidate_attempt(task: dict[str, Any], meta: dict[str, Any], error: str) -> tuple[int, int, int]:
    cand_idx = int(meta.get("candidate_index") or 0)
    cand_attempt = int(meta.get("candidate_attempt") or 0) + 1
    cand_max = int(meta.get("candidate_max_attempt") or 2)
    meta["candidate_attempt"] = cand_attempt
    attempts = meta.get("attempts")
    if not isinstance(attempts, list):
        attempts = []
    attempts.append(
        {
            "ts": utc_now_iso_z(timespec="seconds"),
            "article_id": str(task.get("article_id") or task.get("item_id") or ""),
            "result": "failed",
            "error": str(error or "")[:500],
        }
    )
    meta["attempts"] = attempts
    return cand_idx, cand_attempt, cand_max


async def _retry_same_candidate(pool: SQLitePool, *, task_id: str, error: str, next_run_after_sec: int, meta: dict[str, Any]) -> None:
    await pool.execute(
        """
        UPDATE crawler.crawler_delivery_tasks
        SET attempt=attempt+1,
            status=CASE WHEN (attempt+1) >= max_attempt THEN 'failed' ELSE 'pending' END,
            run_after=CASE WHEN (attempt+1) >= max_attempt THEN run_after ELSE now() + make_interval(secs => $3) END,
            locked_at=NULL,
            lock_owner=NULL,
            last_error=$2,
            meta=$4::jsonb,
            updated_at=now()
        WHERE id=$1
        """,
        task_id,
        error,
        int(next_run_after_sec),
        json.dumps(meta, ensure_ascii=False),
    )


def _candidate_payload(candidate: Any) -> tuple[int, str] | None:
    if not isinstance(candidate, dict):
        return None
    article_id = str(candidate.get("article_id") or candidate.get("item_id") or "")
    magnet = str(candidate.get("magnet") or "")
    if not article_id or not magnet:
        return None
    try:
        return int(article_id), magnet
    except (TypeError, ValueError, OverflowError):
        return None


def _task_target_key(task: dict[str, Any]) -> str:
    target_key = str(task.get("target_key") or "").strip()
    if target_key:
        return target_key
    deliver_to = str(task.get("deliver_to") or "").strip()
    save_path = str(task.get("save_path") or "")
    return f"legacy:{deliver_to}:{save_path}"


async def _candidate_exists(pool: SQLitePool, *, article_id: int, deliver_to: str, target_key: str, task_id: str) -> bool:
    return bool(
        await pool.fetchone_optional(
            """
            SELECT 1 FROM crawler.crawler_delivery_tasks
            WHERE article_id=$1 AND deliver_to=$2 AND target_key=$3 AND id<>$4
            LIMIT 1
            """,
            article_id,
            deliver_to,
            target_key,
            task_id,
        )
    )


async def _next_fallback_candidate(pool: SQLitePool, *, task: dict[str, Any], candidates: list[Any], start_idx: int) -> tuple[int, int, str] | None:
    deliver_to = str(task.get("deliver_to") or "")
    target_key = _task_target_key(task)
    task_id = str(task.get("id"))
    for idx in range(start_idx, len(candidates)):
        payload = _candidate_payload(candidates[idx])
        if payload is None:
            continue
        article_id, magnet = payload
        if await _candidate_exists(pool, article_id=article_id, deliver_to=deliver_to, target_key=target_key, task_id=task_id):
            continue
        return idx, article_id, magnet
    return None


async def _switch_fallback_candidate(
    pool: SQLitePool,
    *,
    task_id: str,
    error: str,
    meta: dict[str, Any],
    next_idx: int,
    article_id: int,
    magnet: str,
) -> None:
    meta["candidate_index"] = next_idx
    meta["candidate_attempt"] = 0
    await pool.execute(
        """
        UPDATE crawler.crawler_delivery_tasks
        SET attempt=attempt+1,
            status=CASE WHEN (attempt+1) >= max_attempt THEN 'failed' ELSE 'pending' END,
            run_after=CASE WHEN (attempt+1) >= max_attempt THEN run_after ELSE now() END,
            locked_at=NULL,
            lock_owner=NULL,
            last_error=$2,
            article_id=$3,
            magnet=$4,
            meta=$5::jsonb,
            updated_at=now()
        WHERE id=$1
        """,
        task_id,
        f"{error} | fallback_to_{next_idx}",
        article_id,
        magnet,
        json.dumps(meta, ensure_ascii=False),
    )


async def _mark_candidate_exhausted(
    pool: SQLitePool,
    *,
    task_id: str,
    error: str,
    meta: dict[str, Any],
    reason: str,
) -> None:
    await pool.execute(
        """
        UPDATE crawler.crawler_delivery_tasks
        SET status='failed',
            attempt=attempt+1,
            last_error=$2,
            meta=$3::jsonb,
            updated_at=now()
        WHERE id=$1
        """,
        task_id,
        f"{error} | {reason}",
        json.dumps(meta, ensure_ascii=False),
    )


async def mark_delivery_failed(
    pool: SQLitePool,
    task_or_id: str | dict[str, Any],
    *,
    error: str,
    next_run_after_sec: int,
) -> None:
    """Reschedule a delivery task and advance fallback candidates when available."""
    task = _delivery_task_dict(task_or_id)
    if task is None:
        return
    task_id = str(task.get("id"))
    meta = _delivery_meta(task)
    candidates = meta.get("candidates") or []
    if not isinstance(candidates, list) or not candidates:
        await _mark_failed_without_candidates(pool, task_id=task_id, error=error, next_run_after_sec=next_run_after_sec)
        return
    cand_idx, cand_attempt, cand_max = _record_candidate_attempt(task, meta, error)
    if cand_attempt < cand_max:
        await _retry_same_candidate(pool, task_id=task_id, error=error, next_run_after_sec=next_run_after_sec, meta=meta)
        return
    if str(meta.get("mode") or "").strip().lower() == "explicit":
        await _mark_candidate_exhausted(
            pool,
            task_id=task_id,
            error=error,
            meta=meta,
            reason="explicit_candidate_exhausted",
        )
        return
    fallback = await _next_fallback_candidate(pool, task=task, candidates=candidates, start_idx=cand_idx + 1)
    if fallback is None:
        await _mark_candidate_exhausted(pool, task_id=task_id, error=error, meta=meta, reason="fallback_exhausted")
        return
    next_idx, article_id, magnet = fallback
    await _switch_fallback_candidate(pool, task_id=task_id, error=error, meta=meta, next_idx=next_idx, article_id=article_id, magnet=magnet)
