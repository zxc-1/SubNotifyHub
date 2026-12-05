"""Admin routes: 任务页的计划增删改查、立即运行和任务看板（从 routes_crawler_api 拆出，主文件已贴着模块化行数红线）。

前缀、鉴权与主文件一致。``_uc`` / ``_unwrap_uc`` / ``ok_envelope`` / ``_safe_int`` 经主文件的模块对象引用，
测试对 ``routes_crawler_api._uc`` 的打桩仍能拦截这里的接口。plan → task 的字段映射见主文件文档字符串。
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request

from core.bool_flags import parse_bool_flag
from crawler.plans.store import _norm_keywords as _store_norm_keywords
from crawler.plugins.source_metadata import build_sources_meta_from_config, clamp_page_limit_for_sources
from services.crawler.run_view_service import build_task_run_view

from . import routes_crawler_api as crawler_api
from .routes_base import get_admin_user

router = APIRouter(prefix="/admin/crawler/api", tags=["crawler"])

_TASK_UPSERT_BODY = Body(default_factory=dict)


# ---------------------------------------------------------------------------
# Tasks helpers (plan -> task)
# ---------------------------------------------------------------------------

_RE_HOURLY = re.compile(r"^\s*0\s+\*\s+\*\s+\*\s+\*\s*$")
_RE_DAILY = re.compile(r"^\s*0\s+\d{1,2}\s+\*\s+\*\s+\*\s*$")
_RE_WEEKLY = re.compile(r"^\s*0\s+\d{1,2}\s+\*\s+\*\s+[0-7]\s*$")


def _cron_to_freq(cron_enabled: bool, cron_expr: str) -> str:
    if not cron_enabled:
        return "manual"
    expr = (cron_expr or "").strip()
    if not expr:
        return "manual"
    if _RE_HOURLY.match(expr):
        return "hourly"
    if _RE_WEEKLY.match(expr):
        return "weekly"
    if _RE_DAILY.match(expr):
        return "daily"
    return "cron"


def _freq_to_cron(freq: str) -> tuple[bool, str]:
    f = (freq or "").strip().lower()
    if f == "hourly":
        return True, "0 * * * *"
    if f == "daily":
        return True, "0 3 * * *"
    if f == "weekly":
        return True, "0 3 * * 1"
    return False, "0 3 * * *"


def _flatten_sections(plan: dict[str, Any]) -> list[str]:
    sources = plan.get("sources") or []
    sections = plan.get("sections") or {}
    if not isinstance(sections, dict):
        return []
    source_order = list(sources) or list(sections.keys())
    seen: set[str] = set()
    out: list[str] = []
    for source in source_order:
        for section in sections.get(source) or []:
            if section and section not in seen:
                seen.add(section)
                out.append(section)
    return out


def _to_task(plan: dict[str, Any], runs: list[dict[str, Any]] | None) -> dict[str, Any]:
    runs = runs or []
    enabled = parse_bool_flag(plan.get("enabled", True), default=True)
    cron_enabled = parse_bool_flag(plan.get("cron_enabled"), default=False)
    page_limit = crawler_api._safe_int(plan.get("page_limit") or 9, default=9)
    view = build_task_run_view(enabled=enabled, runs=runs)
    return {
        "id": str(plan.get("id") or ""),
        "name": str(plan.get("name") or ""),
        "enabled": enabled,
        "sources": list(plan.get("sources") or []),
        "sections": _flatten_sections(plan),
        "sections_by_source": dict(plan.get("sections") or {}) if isinstance(plan.get("sections"), dict) else {},
        "keywords": _store_norm_keywords(plan.get("keywords")),
        "page_limit": page_limit,
        "freq": _cron_to_freq(cron_enabled, str(plan.get("cron_expr") or "")),
        "lastRun": view.last_run_ms,
        "lastCount": view.last_count,
        "lastOk": view.last_ok,
        "runStatus": view.run_status,
        "healthStatus": view.health_status,
        "spark": view.spark,
    }


def _payload_to_plan(body: dict[str, Any], *, include_keywords: bool = True) -> dict[str, Any]:
    from crawler.config import load_crawler_config

    raw_sources = body.get("sources") or []
    sources = raw_sources if isinstance(raw_sources, list) else []
    sections_map: dict[str, list[str]] = {}
    raw_sections_by_source = body.get("sections_by_source")
    if isinstance(raw_sections_by_source, dict):
        for source, sections in raw_sections_by_source.items():
            if str(source or "").strip() and isinstance(sections, list):
                sections_map[str(source).strip()] = [str(s).strip() for s in sections if str(s).strip()]
    else:
        sections_arr = body.get("sections") or []
        if sources and isinstance(sections_arr, list):
            sections_map[str(sources[0])] = [str(s).strip() for s in sections_arr if str(s).strip()]
    cron_enabled, cron_expr = _freq_to_cron(str(body.get("freq") or "manual"))
    meta = build_sources_meta_from_config(load_crawler_config())
    payload: dict[str, Any] = {
        "name": str(body.get("name") or "").strip() or "未命名计划",
        "enabled": parse_bool_flag(body.get("enabled", True), default=True),
        "sources": list(sources),
        "sections": sections_map,
        "discover_mode": "stop_tid",
        "page_limit": clamp_page_limit_for_sources(body.get("page_limit"), list(sources), meta),
        "cron_enabled": cron_enabled,
        "cron_expr": cron_expr,
    }
    if include_keywords:
        payload["keywords"] = _store_norm_keywords(body.get("keywords"))
    return payload


# ---------------------------------------------------------------------------
# Tasks endpoints
# ---------------------------------------------------------------------------


async def _gather_tasks(request: Request) -> tuple[bool, list[dict[str, Any]] | None, dict[str, Any]]:
    plans_resp = await crawler_api._uc(request).list_plans()
    ok, plans_data, error = crawler_api._unwrap_uc(plans_resp)
    if not ok:
        return False, None, error
    plans = list((plans_data or {}).get("plans") or [])

    out: list[dict[str, Any]] = []
    uc = crawler_api._uc(request)
    for plan in plans:
        plan_id = str(plan.get("id") or "")
        runs: list[dict[str, Any]] = []
        if plan_id:
            try:
                runs_resp = await uc.list_runs(plan_id=plan_id, limit=7, offset=0)
                ok_r, runs_data, _ = crawler_api._unwrap_uc(runs_resp)
                if ok_r and isinstance(runs_data, dict):
                    raw_runs = runs_data.get("runs") or []
                    if isinstance(raw_runs, list):
                        runs = raw_runs
            except Exception:
                runs = []
        out.append(_to_task(plan, runs))
    return True, out, {}


@router.get("/tasks")
async def list_tasks(
    request: Request,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    ok, tasks, error = await _gather_tasks(request)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return crawler_api.ok_envelope(tasks or [])


async def _task_by_plan_id(request: Request, plan_id: str) -> dict[str, Any]:
    plans_resp = await crawler_api._uc(request).list_plans()
    _, plans_data, _ = crawler_api._unwrap_uc(plans_resp)
    plans = list((plans_data or {}).get("plans") or [])
    plan = next((p for p in plans if str(p.get("id") or "") == plan_id), {})
    if not plan:
        return {}
    try:
        runs_resp = await crawler_api._uc(request).list_runs(plan_id=plan_id, limit=7, offset=0)
        _, runs_data, _ = crawler_api._unwrap_uc(runs_resp)
        runs = list((runs_data or {}).get("runs") or [])
    except Exception:
        runs = []
    return _to_task(plan, runs)


@router.post("/tasks/upsert")
async def upsert_task(
    request: Request,
    body: dict[str, Any] = _TASK_UPSERT_BODY,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    plan_id = str(body.get("id") or "").strip()
    plan_body = _payload_to_plan(body, include_keywords="keywords" in body)
    if plan_id:
        resp = await crawler_api._uc(request).update_plan(plan_id, plan_body)
    else:
        resp = await crawler_api._uc(request).create_plan(plan_body)
    ok, data, error = crawler_api._unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    plan = (data or {}).get("plan") or {}
    new_id = plan_id or str(plan.get("id") or "")
    if new_id:
        return crawler_api.ok_envelope(await _task_by_plan_id(request, new_id))
    return crawler_api.ok_envelope(_to_task(plan, []))


@router.post("/tasks/remove")
async def remove_task(
    request: Request,
    id: str = Query(...),
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await crawler_api._uc(request).delete_plan(id)
    ok, _, error = crawler_api._unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return crawler_api.ok_envelope({"id": id})


@router.post("/tasks/toggle")
async def toggle_task(
    request: Request,
    id: str = Query(...),
    enabled: bool = Query(...),
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await crawler_api._uc(request).update_plan(id, {"enabled": bool(enabled)})
    ok, _, error = crawler_api._unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return crawler_api.ok_envelope(await _task_by_plan_id(request, id))


@router.post("/tasks/run")
async def run_task(
    request: Request,
    id: str = Query(...),
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await crawler_api._uc(request).run_plan_once(plan_id=id)
    ok, data, error = crawler_api._unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    task = await _task_by_plan_id(request, id)
    # 这一轮可能还没跑完（run_status=running：剩下的作业在后台 worker 手里，workers_active=False 时没人接着跑），前端据此不报「完成」
    run = data if isinstance(data, dict) else {}
    tail = {"run_status": str(run.get("run_status") or ""), "workers_active": bool(run.get("workers_active"))}
    return crawler_api.ok_envelope({"task": task, "got": int(task.get("lastCount") or 0), **tail})


# ---------------------------------------------------------------------------
# Dashboard / stats
# ---------------------------------------------------------------------------

_VALID_RANGES = {"day", "week", "month"}


@router.get("/task-dash")
async def task_dashboard(
    request: Request,
    range: str = "day",
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    rng = (range or "day").strip().lower()
    if rng not in _VALID_RANGES:
        rng = "day"
    resp = await crawler_api._uc(request).task_dashboard(range=rng)
    ok, data, error = crawler_api._unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    payload = dict(data or {})
    payload.setdefault("live_run", None)
    return crawler_api.ok_envelope(payload)
