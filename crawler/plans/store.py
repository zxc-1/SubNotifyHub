from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _jsonable(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return v
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return {} if s == "{}" else []
        try:
            return json.loads(s)
        except Exception:
            return v
    return v


def _norm_sources(xs: Iterable[str]) -> list[str]:
    out: list[str] = []
    for x in xs or []:
        s = str(x or "").strip()
        if not s:
            continue
        if s not in out:
            out.append(s)
    return out


def _norm_keywords(xs: Any) -> list[str]:
    if xs is None or isinstance(xs, dict):
        return []
    if isinstance(xs, (list, tuple)):
        items = xs
    elif isinstance(xs, set):
        items = sorted(xs, key=lambda x: str(x or "").strip())
    else:
        items = [xs]
    out: list[str] = []
    for x in items:
        s = str(x or "").strip()
        if not s:
            continue
        if s not in out:
            out.append(s)
    return out


def _norm_sections(sections: Any) -> dict[str, list[str]]:
    if not isinstance(sections, dict):
        return {}
    out: dict[str, list[str]] = {}
    for k, v in sections.items():
        src = str(k or "").strip()
        if not src:
            continue
        arr: list[str] = []
        if isinstance(v, list):
            for it in v:
                sec = str(it or "").strip()
                if sec and sec not in arr:
                    arr.append(sec)
        out[src] = arr
    return out


async def list_plans(pool) -> list[dict[str, Any]]:
    rows = await pool.fetchall(
        """
        SELECT id::text AS id,
               name,
               enabled,
               sources,
               sections,
               keywords,
               discover_mode,
               page_limit,
               cron_enabled,
               cron_expr,
               last_run_at,
               last_run_summary,
               created_at,
               updated_at
        FROM crawler.crawler_plans
        ORDER BY updated_at DESC, created_at DESC
        """
    )
    out: list[dict[str, Any]] = []
    for r in rows or []:
        out.append(
            {
                "id": str(r.get("id")),
                "name": str(r.get("name") or ""),
                "enabled": bool(r.get("enabled")),
                "sources": _norm_sources(_jsonable(r.get("sources")) or []),
                "sections": _norm_sections(_jsonable(r.get("sections")) or {}),
                "keywords": _norm_keywords(_jsonable(r.get("keywords"))),
                "discover_mode": str(r.get("discover_mode") or "stop_tid"),
                "page_limit": int(r.get("page_limit") or 9),
                "cron_enabled": bool(r.get("cron_enabled")),
                "cron_expr": str(r.get("cron_expr") or "0 3 * * *"),
                "last_run_at": (r.get("last_run_at").isoformat() if r.get("last_run_at") else None),
                "last_run_summary": _jsonable(r.get("last_run_summary")) or {},
                "created_at": (r.get("created_at").isoformat() if r.get("created_at") else None),
                "updated_at": (r.get("updated_at").isoformat() if r.get("updated_at") else None),
            }
        )
    return out


async def get_plan(pool, plan_id: str) -> dict[str, Any] | None:
    row = await pool.fetchone_optional(
        """
        SELECT id::text AS id,
               name,
               enabled,
               sources,
               sections,
               keywords,
               discover_mode,
               page_limit,
               cron_enabled,
               cron_expr,
               last_run_at,
               last_run_summary,
               created_at,
               updated_at
        FROM crawler.crawler_plans
        WHERE id=$1::uuid
        """,
        plan_id,
    )
    if not row:
        return None
    return {
        "id": str(row.get("id")),
        "name": str(row.get("name") or ""),
        "enabled": bool(row.get("enabled")),
        "sources": _norm_sources(_jsonable(row.get("sources")) or []),
        "sections": _norm_sections(_jsonable(row.get("sections")) or {}),
        "keywords": _norm_keywords(_jsonable(row.get("keywords"))),
        "discover_mode": str(row.get("discover_mode") or "stop_tid"),
        "page_limit": int(row.get("page_limit") or 9),
        "cron_enabled": bool(row.get("cron_enabled")),
        "cron_expr": str(row.get("cron_expr") or "0 3 * * *"),
        "last_run_at": (row.get("last_run_at").isoformat() if row.get("last_run_at") else None),
        "last_run_summary": _jsonable(row.get("last_run_summary")) or {},
        "created_at": (row.get("created_at").isoformat() if row.get("created_at") else None),
        "updated_at": (row.get("updated_at").isoformat() if row.get("updated_at") else None),
    }


async def create_plan(
    pool,
    *,
    name: str,
    enabled: bool,
    sources: list[str],
    sections: dict[str, list[str]],
    discover_mode: str,
    page_limit: int,
    cron_enabled: bool,
    cron_expr: str,
    keywords: list[str] | None = None,
) -> str:
    plan_id = str(uuid.uuid4())
    await pool.execute(
        """
        INSERT INTO crawler.crawler_plans (
          id, name, enabled, sources, sections, keywords, discover_mode, page_limit,
          cron_enabled, cron_expr, created_at, updated_at
        ) VALUES (
          $1::uuid, $2::text, $3::boolean,
          $4::jsonb, $5::jsonb, $6::jsonb,
          $7::text, $8::int,
          $9::boolean, $10::text,
          now(), now()
        )
        """,
        plan_id,
        name,
        parse_bool_flag(enabled, default=True),
        _norm_sources(sources),
        _norm_sections(sections),
        _norm_keywords(_jsonable(keywords)),
        (discover_mode or "stop_tid"),
        int(page_limit or 9),
        parse_bool_flag(cron_enabled, default=False),
        (cron_expr or "0 3 * * *"),
    )
    return plan_id


async def update_plan(pool, plan_id: str, patch: dict[str, Any]) -> bool:
    # Build a minimal SET clause (safe, explicit)
    sets: list[str] = []
    args: list[Any] = [plan_id]

    def add(col: str, sql_cast: str, v: Any):
        sets.append(f"{col}=${len(args) + 1}{sql_cast}")
        args.append(v)

    if "name" in patch:
        add("name", "::text", str(patch.get("name") or ""))
    if "enabled" in patch:
        add("enabled", "::boolean", parse_bool_flag(patch.get("enabled"), default=False))
    if "sources" in patch:
        add("sources", "::jsonb", _norm_sources(patch.get("sources") or []))
    if "sections" in patch:
        add("sections", "::jsonb", _norm_sections(patch.get("sections") or {}))
    if "keywords" in patch:
        add("keywords", "::jsonb", _norm_keywords(_jsonable(patch.get("keywords"))))
    if "discover_mode" in patch:
        add("discover_mode", "::text", str(patch.get("discover_mode") or "stop_tid"))
    if "page_limit" in patch:
        add("page_limit", "::int", int(patch.get("page_limit") or 9))
    if "cron_enabled" in patch:
        add("cron_enabled", "::boolean", parse_bool_flag(patch.get("cron_enabled"), default=False))
    if "cron_expr" in patch:
        add("cron_expr", "::text", str(patch.get("cron_expr") or "0 3 * * *"))

    # nothing to update
    if not sets:
        return True

    sets.append("updated_at=now()")
    sql = "UPDATE crawler.crawler_plans SET " + ", ".join(sets) + " WHERE id=$1::uuid"
    await pool.execute(sql, *args)
    return True


async def delete_plan(pool, plan_id: str) -> bool:
    await pool.execute("DELETE FROM crawler.crawler_plans WHERE id=$1::uuid", plan_id)
    return True


async def ensure_default_plan(pool, *, name: str, defaults: dict[str, Any]) -> str | None:
    """Create a default plan when there is no plan.

    Returns created plan_id, or None when a plan already exists.
    """
    row = await pool.fetchone_optional("SELECT id::text AS id FROM crawler.crawler_plans LIMIT 1")
    if row:
        return None
    plan_id = await create_plan(
        pool,
        name=name,
        enabled=parse_bool_flag(defaults.get("enabled", True), default=True),
        sources=_norm_sources(defaults.get("sources") or ["sehuatang"]),
        sections=_norm_sections(defaults.get("sections") or {}),
        keywords=_norm_keywords(_jsonable(defaults.get("keywords"))),
        discover_mode=str(defaults.get("discover_mode") or "stop_tid"),
        page_limit=int(defaults.get("page_limit") or 9),
        cron_enabled=parse_bool_flag(defaults.get("cron_enabled", False), default=False),
        cron_expr=str(defaults.get("cron_expr") or "0 3 * * *"),
    )
    biz.info("ℹ️ 已自动创建默认采集计划（PR1）", plan_id=plan_id, plan_name=name)
    return plan_id


async def list_enabled_cron_plans(pool) -> list[dict[str, Any]]:
    """List plans that are enabled and have cron enabled.

    Used by Step2 PR2 planner loop.
    """
    rows = await pool.fetchall(
        """
        SELECT id::text AS id,
               name,
               enabled,
               sources,
               sections,
               keywords,
               discover_mode,
               page_limit,
               cron_enabled,
               cron_expr,
               last_run_at,
               last_run_summary,
               created_at,
               updated_at
        FROM crawler.crawler_plans
        WHERE enabled=true AND cron_enabled=true AND coalesce(nullif(cron_expr,''),'') <> ''
        ORDER BY updated_at DESC, created_at DESC
        """
    )
    out: list[dict[str, Any]] = []
    for r in rows or []:
        out.append(
            {
                "id": str(r.get("id")),
                "name": str(r.get("name") or ""),
                "enabled": bool(r.get("enabled")),
                "sources": _norm_sources(_jsonable(r.get("sources")) or []),
                "sections": _norm_sections(_jsonable(r.get("sections")) or {}),
                "keywords": _norm_keywords(_jsonable(r.get("keywords"))),
                "discover_mode": str(r.get("discover_mode") or "stop_tid"),
                "page_limit": int(r.get("page_limit") or 9),
                "cron_enabled": bool(r.get("cron_enabled")),
                "cron_expr": str(r.get("cron_expr") or "0 3 * * *"),
                "last_run_at": (r.get("last_run_at").isoformat() if r.get("last_run_at") else None),
                "last_run_summary": _jsonable(r.get("last_run_summary")) or {},
                "created_at": (r.get("created_at").isoformat() if r.get("created_at") else None),
                "updated_at": (r.get("updated_at").isoformat() if r.get("updated_at") else None),
            }
        )
    return out
