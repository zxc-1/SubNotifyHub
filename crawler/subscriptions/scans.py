from __future__ import annotations

import json
import uuid
from typing import Any

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


def _ts(v: Any) -> str | None:
    try:
        return v.isoformat() if v else None
    except Exception:
        return None


def _as_dict(v: Any) -> dict[str, Any]:
    if isinstance(v, dict):
        return dict(v)
    if isinstance(v, str):
        try:
            parsed = json.loads(v) or {}
            return dict(parsed) if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


async def create_scan(
    pool,
    *,
    trigger: str,
    subscription_id: str | None = None,
    trace_id: str | None = None,
) -> str:
    scan_id = str(uuid.uuid4())
    trig = (trigger or "cron").strip() or "cron"

    row = await pool.fetchone_optional(
        """
        INSERT INTO crawler.crawler_subscription_scans (
          id, trigger, status, subscription_id,
          started_at, finished_at,
          summary, trace_id,
          created_at, updated_at
        ) VALUES (
          $1::uuid, $2::text, 'running', $3::uuid,
          now(), NULL,
          '{}'::jsonb, $4::text,
          now(), now()
        )
        RETURNING id::text AS id
        """,
        scan_id,
        trig,
        subscription_id,
        (trace_id or "")[:200] if trace_id else None,
    )
    if not row:
        # Should not happen; but keep behavior explicit.
        raise RuntimeError("create_scan_failed")
    return str(row.get("id"))


async def finish_scan(
    pool,
    *,
    scan_id: str,
    status: str,
    summary: dict[str, Any] | None = None,
) -> None:
    st = (status or "success").strip() or "success"
    await pool.execute(
        """
        UPDATE crawler.crawler_subscription_scans
        SET status=$2::text,
            summary=$3::jsonb,
            finished_at=now(),
            updated_at=now()
        WHERE id=$1::uuid
        """,
        scan_id,
        st,
        json.dumps(summary or {}, ensure_ascii=False),
    )


async def get_scan(pool, *, scan_id: str) -> dict[str, Any] | None:
    row = await pool.fetchone_optional(
        """
        SELECT
          id::text AS id,
          trigger,
          status,
          subscription_id::text AS subscription_id,
          started_at,
          finished_at,
          summary,
          trace_id,
          created_at,
          updated_at
        FROM crawler.crawler_subscription_scans
        WHERE id=$1::uuid
        """,
        scan_id,
    )
    if not row:
        return None

    return {
        "id": str(row.get("id")),
        "trigger": str(row.get("trigger") or ""),
        "status": str(row.get("status") or ""),
        "subscription_id": str(row.get("subscription_id") or "") or None,
        "summary": _as_dict(row.get("summary")),
        "trace_id": str(row.get("trace_id") or ""),
        "started_at": _ts(row.get("started_at")),
        "finished_at": _ts(row.get("finished_at")),
        "created_at": _ts(row.get("created_at")),
        "updated_at": _ts(row.get("updated_at")),
    }


async def list_scans(
    pool,
    *,
    subscription_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    limit = max(1, min(200, int(limit or 50)))
    offset = max(0, int(offset or 0))

    if subscription_id:
        rows = await pool.fetchall(
            """
            SELECT
              id::text AS id,
              trigger,
              status,
              subscription_id::text AS subscription_id,
              started_at,
              finished_at,
              summary,
              trace_id,
              created_at,
              updated_at
            FROM crawler.crawler_subscription_scans
            WHERE subscription_id=$1::uuid
            ORDER BY started_at DESC
            LIMIT $2 OFFSET $3
            """,
            subscription_id,
            limit,
            offset,
        )
    else:
        rows = await pool.fetchall(
            """
            SELECT
              id::text AS id,
              trigger,
              status,
              subscription_id::text AS subscription_id,
              started_at,
              finished_at,
              summary,
              trace_id,
              created_at,
              updated_at
            FROM crawler.crawler_subscription_scans
            ORDER BY started_at DESC
            LIMIT $1 OFFSET $2
            """,
            limit,
            offset,
        )

    out: list[dict[str, Any]] = []
    for r in rows or []:
        out.append(
            {
                "id": str(r.get("id")),
                "trigger": str(r.get("trigger") or ""),
                "status": str(r.get("status") or ""),
                "subscription_id": str(r.get("subscription_id") or "") or None,
                "summary": _as_dict(r.get("summary")),
                "trace_id": str(r.get("trace_id") or ""),
                "started_at": _ts(r.get("started_at")),
                "finished_at": _ts(r.get("finished_at")),
                "created_at": _ts(r.get("created_at")),
                "updated_at": _ts(r.get("updated_at")),
            }
        )
    return out


async def list_scan_tasks(
    pool,
    *,
    scan_id: str,
    limit: int = 200,
    offset: int = 0,
) -> list[dict[str, Any]]:
    limit = max(1, min(500, int(limit or 200)))
    offset = max(0, int(offset or 0))

    rows = await pool.fetchall(
        """
        SELECT
          id::text AS id,
          subscription_id::text AS subscription_id,
          scan_id::text AS scan_id,
          article_id,
          article_id::text AS item_id,
          deliver_to,
          save_path,
          status,
          attempt,
          max_attempt,
          last_error,
          meta,
          created_at,
          updated_at
        FROM crawler.crawler_delivery_tasks
        WHERE scan_id=$1::uuid
        ORDER BY created_at DESC
        LIMIT $2 OFFSET $3
        """,
        scan_id,
        limit,
        offset,
    )

    out: list[dict[str, Any]] = []
    for r in rows or []:
        out.append(
            {
                "id": str(r.get("id")),
                "subscription_id": str(r.get("subscription_id") or "") or None,
                "scan_id": str(r.get("scan_id") or "") or None,
                "article_id": int(r.get("article_id") or 0),
                "item_id": str(r.get("item_id") or ""),
                "deliver_to": str(r.get("deliver_to") or ""),
                "save_path": str(r.get("save_path") or ""),
                "status": str(r.get("status") or ""),
                "attempt": int(r.get("attempt") or 0),
                "max_attempt": int(r.get("max_attempt") or 0),
                "last_error": str(r.get("last_error") or ""),
                "meta": _as_dict(r.get("meta")),
                "created_at": _ts(r.get("created_at")),
                "updated_at": _ts(r.get("updated_at")),
            }
        )
    return out
