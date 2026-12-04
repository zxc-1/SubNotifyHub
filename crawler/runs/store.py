from __future__ import annotations

import asyncio
import uuid
from datetime import datetime
from typing import Any, Callable, Optional

from core.logging import get_biz_logger
from core.loop_local import loop_local

biz = get_biz_logger(__name__)

# ---- WebSocket 实时推送回调钩子 ----
# 在 bootstrap 层注入，避免 store 层反向依赖 websocket 模块。
_on_run_status_change: Callable[[dict[str, Any]], None] | None = None


def set_on_run_status_change(callback: Callable[[dict[str, Any]], None]) -> None:
    """注入 run 状态变更回调（用于 WebSocket 实时推送）。

    回调接收参数：
    - run_id: str
    - plan_id: str
    - status: 'running' | 'success' | 'failed'
    - summary: dict (jobs_total, jobs_success, jobs_failed, etc.)
    - finished_at: str (ISO 8601, 仅终态)
    """
    global _on_run_status_change
    _on_run_status_change = callback


def run_creation_lock() -> asyncio.Lock:
    """定时和「立即运行」建 run 前都要拿这把锁：查「有没有在跑的 run」和建 run 之间不能让另一边插进来。"""
    return loop_local("crawler:runs:creation_lock", asyncio.Lock)


async def has_running_run(pool, *, plan_id: str) -> bool:
    row = await pool.fetchone_optional(
        """
        SELECT 1
        FROM crawler.crawler_runs
        WHERE plan_id=$1::uuid AND status='running'
        LIMIT 1
        """,
        plan_id,
    )
    return bool(row)


async def find_live_run(pool, *, plan_id: str, workers_active: bool, stale_after_s: int) -> dict[str, Any] | None:
    """该计划还在跑的 run，没有返回 None。「立即运行」建 run 前用它避免两个 run 同时抓同一批版块。

    定时 run（cron / startup）和上一次立即运行都算：采集服务开着时，立即运行跑完自己那段就返回，
    剩下的作业还在后台 worker 手里，这一轮可能还要跑十几分钟。
    worker 在跑时，有排队或进行中的作业都算还在跑；心跳过期的作业会被 reaper 放回重跑，也算。
    定时 run 刚建好、还没规划出作业也算；手动 run 不算这种：立即运行在排队锁里建 run、规划完作业才放锁，
    下一个立即运行看到的没有作业的手动 run 只会是规划出错、或进程崩溃留下的。
    worker 没在跑（采集关着、或本进程没起 worker）时只认心跳新鲜的进行中作业：排队作业没人会去跑，
    算进去的话关掉采集后剩下的作业会把「立即运行」永远挡住。
    """
    row = await pool.fetchone_optional(
        """
        SELECT r.id AS id, COALESCE(r.trigger, 'manual') AS trigger, r.started_at AS started_at
        FROM crawler.crawler_runs r
        WHERE r.plan_id=$1::uuid
          AND r.status='running'
          AND (
            EXISTS (
              SELECT 1 FROM crawler.crawler_jobs j
              WHERE j.run_id = r.id AND j.status = 'running'
                AND j.heartbeat_at >= now() - make_interval(secs => $2)
            )
            OR ($3 = 1 AND EXISTS (
              SELECT 1 FROM crawler.crawler_jobs j
              WHERE j.run_id = r.id AND j.status IN ('pending', 'running')
            ))
            OR ($3 = 1 AND COALESCE(r.trigger, 'manual') <> 'manual'
                AND r.updated_at >= now() - make_interval(secs => $2)
                AND NOT EXISTS (SELECT 1 FROM crawler.crawler_jobs j WHERE j.run_id = r.id))
          )
        ORDER BY r.started_at DESC
        LIMIT 1
        """,
        plan_id,
        int(stale_after_s),
        1 if workers_active else 0,
    )
    if not row:
        return None
    return {"id": str(row.get("id")), "trigger": str(row.get("trigger") or ""), "started_at": row.get("started_at")}


# 网关熔断冷却（web_access/profiles.yaml 的 circuit_breaker_cooldown_sec）里最长的：冷却期内请求直接按 circuit_open 失败，
# 重试提前到这之前只会白烧一次重试。有测试守着它不短于配置里的任何一个 profile。
RETRY_COOLDOWN_FLOOR_S = 180


async def expedite_retry_waits(pool, *, run_id: str, cooldown_floor_s: int = RETRY_COOLDOWN_FLOOR_S) -> dict[str, int | None] | None:
    """run 只在等重试（没有进行中、也没有能领的排队作业，只剩抓失败后退避中的作业）时，把这些作业的重试提前。

    提前到 max(现在, 本 run 最近一次失败 + cooldown_floor_s)，且不晚于原来的 run_after；不改 attempt，
    也不改 updated_at（「最近一次失败」靠它算，只在 meta.expedited_at 记一笔）。run 其实在抓时返回 None、什么都不动。
    返回 {"retry_jobs": 等重试的作业数, "expedited_jobs": 这次提前了几个, "retry_in_s": 最早的重试还要等几秒}。
    """
    state = await pool.fetchone_optional(
        """
        SELECT
          SUM(CASE WHEN status='running' OR (status='pending' AND run_after <= now()) THEN 1 ELSE 0 END) AS active,
          SUM(CASE WHEN status='pending' AND attempt > 0 AND run_after > now() THEN 1 ELSE 0 END) AS waiting,
          MAX(CASE WHEN attempt > 0 THEN updated_at END) AS last_failed_at
        FROM crawler.crawler_jobs
        WHERE run_id=$1::uuid
        """,
        run_id,
    )
    if not state or int(state.get("active") or 0) > 0 or int(state.get("waiting") or 0) <= 0:
        return None
    moved = await pool.fetch(
        """
        UPDATE crawler.crawler_jobs
        SET run_after = MAX(datetime('now'), datetime($2, '+' || $3 || ' seconds')),
            meta = json_set(COALESCE(meta, '{}'), '$.expedited_at', datetime('now'))
        WHERE run_id=$1::uuid
          AND status='pending' AND attempt > 0
          AND run_after > MAX(datetime('now'), datetime($2, '+' || $3 || ' seconds'))
        RETURNING id
        """,
        run_id,
        str(state.get("last_failed_at")),
        int(cooldown_floor_s),
    )
    due = await pool.fetchone_optional(
        """
        SELECT COUNT(*) AS waiting,
               MAX(0, CAST(ROUND((julianday(MIN(run_after)) - julianday('now')) * 86400) AS INTEGER)) AS retry_in_s
        FROM crawler.crawler_jobs
        WHERE run_id=$1::uuid AND status='pending' AND attempt > 0
        """,
        run_id,
    )
    return {
        "retry_jobs": int((due or {}).get("waiting") or 0),
        "expedited_jobs": len(moved),
        "retry_in_s": int((due or {}).get("retry_in_s") or 0),
    }


async def create_run(
    pool,
    *,
    plan: dict[str, Any],
    trigger: str,
    scheduled_for: Optional[datetime],
    trace_id: str | None = None,
) -> str | None:
    """Create a run record.

    Returns run_id when created; returns None when conflict (cron de-dup).
    """

    plan_id = str(plan.get("id") or "").strip()
    if not plan_id:
        raise ValueError("plan.id is required")

    run_id = str(uuid.uuid4())
    plan_name = str(plan.get("name") or "").strip() or "未命名计划"
    trig = str(trigger or "manual").strip() or "manual"

    # Use ON CONFLICT to de-dup cron runs per (plan_id, scheduled_for).
    row = await pool.fetchone_optional(
        """
        INSERT INTO crawler.crawler_runs (
          id, plan_id, plan_name_snapshot,
          trigger, scheduled_for,
          status, summary, trace_id,
          started_at, finished_at,
          created_at, updated_at
        ) VALUES (
          $1::uuid, $2::uuid, $3::text,
          $4::text, $5::timestamptz,
          'running', '{}'::jsonb, $6::text,
          now(), NULL,
          now(), now()
        )
        ON CONFLICT (plan_id, scheduled_for) WHERE scheduled_for IS NOT NULL
        DO NOTHING
        RETURNING id::text AS id
        """,
        run_id,
        plan_id,
        plan_name,
        trig,
        scheduled_for,
        (trace_id or "")[:200] if trace_id else None,
    )
    if not row:
        return None

    created_run_id = str(row.get("id"))

    # WebSocket 实时推送：任务开始
    if _on_run_status_change:
        try:
            _on_run_status_change(
                {
                    "run_id": created_run_id,
                    "plan_id": plan_id,
                    "status": "running",
                    "summary": {},
                    "started_at": datetime.now().isoformat(),
                }
            )
        except Exception as e:
            biz.warn("WebSocket 推送失败：任务已创建，实时通知已忽略。", run_id=created_run_id, error=str(e))

    return created_run_id


async def get_run(pool, run_id: str) -> dict[str, Any] | None:
    row = await pool.fetchone_optional(
        """
        SELECT
          id::text AS id,
          plan_id::text AS plan_id,
          plan_name_snapshot,
          trigger,
          scheduled_for,
          status,
          summary,
          trace_id,
          started_at,
          finished_at,
          created_at,
          updated_at
        FROM crawler.crawler_runs
        WHERE id=$1::uuid
        """,
        run_id,
    )
    if not row:
        return None

    def _ts(k: str) -> str | None:
        v = row.get(k)
        return v.isoformat() if v else None

    return {
        "id": str(row.get("id")),
        "plan_id": str(row.get("plan_id")),
        "plan_name_snapshot": str(row.get("plan_name_snapshot") or ""),
        "trigger": str(row.get("trigger") or ""),
        "scheduled_for": _ts("scheduled_for"),
        "status": str(row.get("status") or ""),
        "summary": row.get("summary") or {},
        "trace_id": str(row.get("trace_id") or ""),
        "started_at": _ts("started_at"),
        "finished_at": _ts("finished_at"),
        "created_at": _ts("created_at"),
        "updated_at": _ts("updated_at"),
    }


async def list_runs(
    pool,
    *,
    plan_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    limit = max(1, min(200, int(limit or 50)))
    offset = max(0, int(offset or 0))

    if plan_id:
        rows = await pool.fetchall(
            """
            SELECT id::text AS id,
                   plan_id::text AS plan_id,
                   plan_name_snapshot,
                   trigger,
                   scheduled_for,
                   status,
                   summary,
                   trace_id,
                   started_at,
                   finished_at,
                   created_at,
                   updated_at
            FROM crawler.crawler_runs
            WHERE plan_id=$1::uuid
            ORDER BY started_at DESC
            LIMIT $2 OFFSET $3
            """,
            plan_id,
            limit,
            offset,
        )
    else:
        rows = await pool.fetchall(
            """
            SELECT id::text AS id,
                   plan_id::text AS plan_id,
                   plan_name_snapshot,
                   trigger,
                   scheduled_for,
                   status,
                   summary,
                   trace_id,
                   started_at,
                   finished_at,
                   created_at,
                   updated_at
            FROM crawler.crawler_runs
            ORDER BY started_at DESC
            LIMIT $1 OFFSET $2
            """,
            limit,
            offset,
        )

    out: list[dict[str, Any]] = []
    for r in rows or []:

        def _ts(v: Any) -> str | None:
            return v.isoformat() if v else None

        out.append(
            {
                "id": str(r.get("id")),
                "plan_id": str(r.get("plan_id")),
                "plan_name_snapshot": str(r.get("plan_name_snapshot") or ""),
                "trigger": str(r.get("trigger") or ""),
                "scheduled_for": _ts(r.get("scheduled_for")),
                "status": str(r.get("status") or ""),
                "summary": r.get("summary") or {},
                "trace_id": str(r.get("trace_id") or ""),
                "started_at": _ts(r.get("started_at")),
                "finished_at": _ts(r.get("finished_at")),
                "created_at": _ts(r.get("created_at")),
                "updated_at": _ts(r.get("updated_at")),
            }
        )
    return out


async def list_run_jobs(
    pool,
    *,
    run_id: str,
    limit: int = 200,
    offset: int = 0,
) -> list[dict[str, Any]]:
    limit = max(1, min(500, int(limit or 200)))
    offset = max(0, int(offset or 0))
    rows = await pool.fetchall(
        """
        SELECT
          id::text AS id,
          queue,
          source,
          kind,
          status,
          params,
          attempt,
          max_attempt,
          last_error,
          meta,
          run_after,
          created_at,
          updated_at
        FROM crawler.crawler_jobs
        WHERE run_id=$1::uuid
        ORDER BY created_at ASC
        LIMIT $2 OFFSET $3
        """,
        run_id,
        limit,
        offset,
    )
    out: list[dict[str, Any]] = []
    for r in rows or []:

        def _ts(v: Any) -> str | None:
            return v.isoformat() if v else None

        out.append(
            {
                "id": str(r.get("id")),
                "queue": str(r.get("queue") or ""),
                "source": str(r.get("source") or ""),
                "kind": str(r.get("kind") or ""),
                "status": str(r.get("status") or ""),
                "params": r.get("params") or {},
                "attempt": int(r.get("attempt") or 0),
                "max_attempt": int(r.get("max_attempt") or 0),
                "last_error": str(r.get("last_error") or ""),
                "meta": r.get("meta") or {},
                "run_after": _ts(r.get("run_after")),
                "created_at": _ts(r.get("created_at")),
                "updated_at": _ts(r.get("updated_at")),
            }
        )
    return out


async def _compute_run_summary(pool, *, run_id: str) -> dict[str, Any]:
    row = await pool.fetchone_optional(
        """
        SELECT
          COUNT(*) AS jobs_total,
          SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END) AS jobs_pending,
          SUM(CASE WHEN status='running' THEN 1 ELSE 0 END) AS jobs_running,
          SUM(CASE WHEN status='done' THEN 1 ELSE 0 END) AS jobs_done,
          SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS jobs_failed,

          COALESCE(SUM(CASE
            WHEN status='done' AND CAST(COALESCE(json_extract(meta, '$.result.saved'), '0') AS INTEGER) >= 0
            THEN CAST(COALESCE(json_extract(meta, '$.result.saved'), '0') AS INTEGER)
            ELSE 0
          END), 0) AS saved,
          COALESCE(SUM(CASE
            WHEN status='done' AND CAST(COALESCE(json_extract(meta, '$.result.detail_enqueued'), '0') AS INTEGER) >= 0
            THEN CAST(COALESCE(json_extract(meta, '$.result.detail_enqueued'), '0') AS INTEGER)
            ELSE 0
          END), 0) AS detail_enqueued,
          COALESCE(SUM(CASE
            WHEN status='done' AND CAST(COALESCE(json_extract(meta, '$.result.offline_enqueued'), '0') AS INTEGER) >= 0
            THEN CAST(COALESCE(json_extract(meta, '$.result.offline_enqueued'), '0') AS INTEGER)
            ELSE 0
          END), 0) AS offline_enqueued,
          COALESCE(SUM(CASE
            WHEN status='done' AND CAST(COALESCE(json_extract(meta, '$.result.errors'), '0') AS INTEGER) >= 0
            THEN CAST(COALESCE(json_extract(meta, '$.result.errors'), '0') AS INTEGER)
            ELSE 0
          END), 0) AS errors
        FROM crawler.crawler_jobs
        WHERE run_id=$1::uuid
        """,
        run_id,
    )
    base = row or {}
    return {
        "jobs_total": int(base.get("jobs_total") or 0),
        "jobs_pending": int(base.get("jobs_pending") or 0),
        "jobs_running": int(base.get("jobs_running") or 0),
        "jobs_done": int(base.get("jobs_done") or 0),
        "jobs_failed": int(base.get("jobs_failed") or 0),
        "saved": int(base.get("saved") or 0),
        "detail_enqueued": int(base.get("detail_enqueued") or 0),
        "offline_enqueued": int(base.get("offline_enqueued") or 0),
        "errors": int(base.get("errors") or 0),
    }


async def update_run_summary(pool, *, run_id: str, summary: dict[str, Any]) -> None:
    await pool.execute(
        """
        UPDATE crawler.crawler_runs
        SET summary=$2::jsonb,
            updated_at=now()
        WHERE id=$1::uuid
        """,
        run_id,
        summary or {},
    )


async def try_finalize_run(pool, *, run_id: str, interrupted: bool = False) -> bool:
    """Finalize run when all jobs are terminal.

    interrupted=True：进程崩溃留下的孤儿 run（一个作业都没规划出来），按失败收尾并在汇总里标 interrupted。

    Returns True when run is finalized by this call.
    """

    run = await get_run(pool, run_id)
    if not run:
        return False
    if str(run.get("status")) != "running":
        return False

    summary = await _compute_run_summary(pool, run_id=run_id)

    # Still in progress
    if int(summary.get("jobs_pending") or 0) > 0 or int(summary.get("jobs_running") or 0) > 0:
        await update_run_summary(pool, run_id=run_id, summary=summary)
        return False

    final_status = "failed" if int(summary.get("jobs_failed") or 0) > 0 else "success"
    if interrupted:
        final_status = "failed"
        summary = {**summary, "interrupted": True}

    # Write run terminal state (idempotent via WHERE status='running').
    row = await pool.fetchone_optional(
        """
        UPDATE crawler.crawler_runs
        SET status=$2::text,
            summary=$3::jsonb,
            finished_at=now(),
            updated_at=now()
        WHERE id=$1::uuid AND status='running'
        RETURNING plan_id::text AS plan_id
        """,
        run_id,
        final_status,
        summary,
    )
    if not row:
        return False

    plan_id = str(row.get("plan_id") or "").strip()
    if plan_id:
        # Update plan last_run_* for UI display.
        await pool.execute(
            """
            UPDATE crawler.crawler_plans
            SET last_run_at=now(),
                last_run_summary=$2::jsonb,
                updated_at=now()
            WHERE id=$1::uuid
            """,
            plan_id,
            summary,
        )

    biz.ok("✅ Run 已完成并写入汇总", run_id=run_id, status=final_status, **summary)

    # WebSocket 实时推送：锁外触发，避免回调阻塞 DB 事务
    if _on_run_status_change:
        try:
            _on_run_status_change(
                {
                    "run_id": run_id,
                    "plan_id": plan_id,
                    "status": final_status,
                    "summary": summary,
                    "finished_at": datetime.now().isoformat(),
                }
            )
        except Exception as e:
            biz.warn("WebSocket 推送失败：任务已完成，实时通知已忽略。", run_id=run_id, error=str(e))

    return True
