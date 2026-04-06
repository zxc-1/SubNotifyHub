from __future__ import annotations

from typing import Any, Callable

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

# Step 5 decision: status_query_handlers 继续复用为 owner module，承载状态聚合所需
# 的纯查询/组装 helper；facade split 之后由 typed service 调用，不再回灌 usecases。


def _logger_or_default(logger: Any) -> Any:
    return logger or biz


async def _load_subscription_counts(
    pool: Any,
    *,
    as_int: Callable[[Any, int], int],
    suppress_func: Callable[..., Any],
    logger: Any,
) -> dict[str, int]:
    counts = {"total": 0, "enabled": 0}
    try:
        row = await pool.fetchone_optional("SELECT COUNT(1) AS n FROM crawler.crawler_subscriptions")
        counts["total"] = as_int((row or {}).get("n"), 0)
        row = await pool.fetchone_optional("SELECT COUNT(1) AS n FROM crawler.crawler_subscriptions WHERE is_enabled=1")
        counts["enabled"] = as_int((row or {}).get("n"), 0)
    except Exception as exc:
        suppress_func(site="services/crawler/status_query_handlers:query_subscription_status:subs", exc=exc, logger=_logger_or_default(logger), fallback=None)
    return counts


async def _load_scan_status(
    pool: Any,
    *,
    as_int: Callable[[Any, int], int],
    suppress_func: Callable[..., Any],
    logger: Any,
) -> dict[str, Any]:
    status: dict[str, Any] = {
        "running_scans": 0,
        "last_status": "",
        "last_scan_at": "",
        "last_scan_id": "",
    }
    try:
        row = await pool.fetchone_optional("SELECT COUNT(1) AS n FROM crawler.crawler_subscription_scans WHERE status='running'")
        status["running_scans"] = as_int((row or {}).get("n"), 0)
        row = await pool.fetchone_optional(
            """
            SELECT id, status, started_at, finished_at
            FROM crawler.crawler_subscription_scans
            ORDER BY COALESCE(finished_at, started_at) DESC, started_at DESC
            LIMIT 1
            """
        )
        if row:
            status["last_status"] = str(row.get("status") or "")
            status["last_scan_at"] = str(row.get("finished_at") or row.get("started_at") or "")
            status["last_scan_id"] = str(row.get("id") or "")
    except Exception as exc:
        suppress_func(site="services/crawler/status_query_handlers:query_subscription_status:scans", exc=exc, logger=_logger_or_default(logger), fallback=None)
    return status


async def query_subscription_status(
    pool: Any,
    *,
    cron_expr: str,
    pool_table_exists: Callable[..., Any],
    as_int: Callable[[Any, int], int],
    suppress_func: Callable[..., Any],
    logger: Any = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "ok": False,
        "cron_expr": cron_expr,
        "total": 0,
        "enabled": 0,
        "running_scans": 0,
        "last_status": "",
        "last_scan_at": "",
        "last_scan_id": "",
    }
    if pool is None:
        return data

    has_subs = await pool_table_exists(pool, schema="crawler", table="crawler_subscriptions")
    has_scans = await pool_table_exists(pool, schema="crawler", table="crawler_subscription_scans")
    if has_subs:
        data.update(await _load_subscription_counts(pool, as_int=as_int, suppress_func=suppress_func, logger=logger))
    if has_scans:
        data.update(await _load_scan_status(pool, as_int=as_int, suppress_func=suppress_func, logger=logger))
    data["ok"] = bool(has_subs or has_scans)
    return data


def _empty_queue_snapshot() -> dict[str, Any]:
    return {
        "ok": False,
        "jobs": {
            "pending": 0,
            "running": 0,
            "failed": 0,
            "http_pending": 0,
            "http_running": 0,
            "browser_pending": 0,
            "browser_running": 0,
        },
        "delivery": {
            "pending": 0,
            "running": 0,
            "submitted": 0,
            "failed": 0,
        },
    }


def _apply_job_row(data: dict[str, Any], *, queue: str, status0: str, count: int) -> None:
    if status0 == "pending":
        data["jobs"]["pending"] += count
        if queue == "http":
            data["jobs"]["http_pending"] += count
        elif queue == "browser":
            data["jobs"]["browser_pending"] += count
        return
    if status0 == "running":
        data["jobs"]["running"] += count
        if queue == "http":
            data["jobs"]["http_running"] += count
        elif queue == "browser":
            data["jobs"]["browser_running"] += count
        return
    if status0 == "failed":
        data["jobs"]["failed"] += count


async def _load_job_queue_counts(
    pool: Any,
    *,
    data: dict[str, Any],
    as_int: Callable[[Any, int], int],
    suppress_func: Callable[..., Any],
    logger: Any,
) -> None:
    try:
        rows = await pool.fetchall(
            """
            SELECT queue, status, COUNT(1) AS n
            FROM crawler.crawler_jobs
            WHERE status IN ('pending','running','failed')
            GROUP BY queue, status
            """
        )
        for row in rows or []:
            _apply_job_row(
                data,
                queue=str(row.get("queue") or "").strip().lower(),
                status0=str(row.get("status") or "").strip().lower(),
                count=as_int(row.get("n"), 0),
            )
    except Exception as exc:
        suppress_func(site="services/crawler/status_query_handlers:query_queue_status:jobs", exc=exc, logger=_logger_or_default(logger), fallback=None)


async def _load_delivery_queue_counts(
    pool: Any,
    *,
    data: dict[str, Any],
    as_int: Callable[[Any, int], int],
    suppress_func: Callable[..., Any],
    logger: Any,
) -> None:
    try:
        rows = await pool.fetchall(
            """
            SELECT status, COUNT(1) AS n
            FROM crawler.crawler_delivery_tasks
            WHERE status IN ('pending','running','submitted','failed')
            GROUP BY status
            """
        )
        for row in rows or []:
            status0 = str(row.get("status") or "").strip().lower()
            if status0 in data["delivery"]:
                data["delivery"][status0] += as_int(row.get("n"), 0)
    except Exception as exc:
        suppress_func(site="services/crawler/status_query_handlers:query_queue_status:delivery", exc=exc, logger=_logger_or_default(logger), fallback=None)


async def query_queue_status(
    pool: Any,
    *,
    pool_table_exists: Callable[..., Any],
    as_int: Callable[[Any, int], int],
    suppress_func: Callable[..., Any],
    logger: Any = None,
) -> dict[str, Any]:
    data = _empty_queue_snapshot()
    if pool is None:
        return data

    has_jobs = await pool_table_exists(pool, schema="crawler", table="crawler_jobs")
    has_delivery = await pool_table_exists(pool, schema="crawler", table="crawler_delivery_tasks")
    if has_jobs:
        await _load_job_queue_counts(pool, data=data, as_int=as_int, suppress_func=suppress_func, logger=logger)
    if has_delivery:
        await _load_delivery_queue_counts(pool, data=data, as_int=as_int, suppress_func=suppress_func, logger=logger)
    data["ok"] = bool(has_jobs or has_delivery)
    return data


def build_status_response(
    *,
    config_snapshot: dict[str, Any],
    db_health: dict[str, Any],
    cd2_health: dict[str, Any],
    circuit_status: dict[str, Any],
    web_access_report: dict[str, Any],
    subscription_status: dict[str, Any],
    queue_status: dict[str, Any],
    resp_ok: Callable[..., dict[str, Any]],
) -> dict[str, Any]:
    return resp_ok(
        {
            "crawler": {
                "ok": bool(config_snapshot.get("crawler_enabled")),
                "enabled": bool(config_snapshot.get("crawler_enabled")),
                "reason": "" if bool(config_snapshot.get("crawler_enabled")) else "crawler_disabled",
            },
            "db": db_health,
            "cron": {"enabled": bool(config_snapshot.get("cron_enabled")), "expr": str(config_snapshot.get("cron_expr") or "")},
            "deliver": {
                "to115": bool(config_snapshot.get("enabled115")),
                "toCD2": bool(config_snapshot.get("enabled_cd2")),
                "notify_enabled": bool(config_snapshot.get("notify_enabled")),
                "cd2_ok": bool(cd2_health.get("cd2_ok")),
            },
            "web_access": {
                "enabled": bool(config_snapshot.get("web_access_enabled")),
                "browser_type": str(config_snapshot.get("browser_type") or "chromium"),
                "timeout_s": float(config_snapshot.get("web_access_timeout_s") or 25.0),
                "max_attempts": int(config_snapshot.get("web_access_max_attempts") or 2),
                "session_ttl_s": float(config_snapshot.get("web_access_session_ttl_s") or 12 * 3600.0),
                "preheat_enabled": bool(config_snapshot.get("web_access_preheat_enabled")),
                "preheat_interval_s": float(config_snapshot.get("web_access_preheat_interval_s") or 900.0),
                "metrics": web_access_report["metrics"],
                "health": web_access_report["health"],
                "sessions": web_access_report["sessions"],
                "domain_governance": web_access_report["domain_governance"],
            },
            "subs": subscription_status,
            "queue": queue_status,
            "circuit": {
                "config": {
                    "fail_threshold": int(config_snapshot.get("circuit_fail_threshold") or 4),
                    "cool_down_s": float(config_snapshot.get("circuit_cool_down_s") or 60.0),
                    "cool_down_jitter_s": float(config_snapshot.get("circuit_cool_down_jitter_s") or 30.0),
                },
                "stats": {
                    "tracked_hosts": int(len(circuit_status.get("rows") or [])),
                    "open_hosts": int(circuit_status.get("open_hosts") or 0),
                    "max_failures": int(circuit_status.get("max_failures") or 0),
                    "max_cool_down_left_s": float(circuit_status.get("max_cool_down_left_s") or 0.0),
                },
                "hosts": list(circuit_status.get("hosts") or []),
            },
        }
    )
