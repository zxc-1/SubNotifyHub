"""Admin routes: NSFW v2 BFF (Backend-For-Frontend).

UI 项目位于 ``static/admin_crawler_v2/``，期望的 API 与现有 ``/admin/crawler/*`` 不直接对应。
本模块作为薄适配层，把 UI 的 schema 翻译到现有 ``CrawlerAdminUsecase``。

约定
----
- 路径前缀：``/admin/crawler/v2/api`` 全部 ``Depends(get_admin_user)``
- 数据来源：统一走 ``_uc(request) = build_crawler_admin_usecase(request)``，禁止直连 DB
- 入参形态（来自 ``static/admin_crawler_v2/src/api/client.js`` 的 ``post(path, params, body)``）：
    * ``deliver / remove / toggle / run`` 均为 **query 参数**
    * ``upsert`` 为 **JSON body**
    * ``refresh`` 无参
- 响应形态：本模块**直接返回项目级 envelope** ``{success, data, error}``
  与 ``core/middleware/response_envelope.py`` 兼容，避免被中间件二次包裹丢字段。
  UI ``client.js`` 自动解 envelope（success=True 取 data；失败 throw Error(code+message)）。

字段映射快查
------------
poster (UI)         ←  article row (BFF)
    id              =  row["id"]
    tid             =  row["tid"]
    title           =  row["title"]
    source          =  row["source"] / row["website"]
    section         =  row["section"] / row["category"]
    cover           =  row["cover_url"]            # map_item_row 已生成
    link            =  row["detail_url"]
    status          =  "new" if "undelivered" else row["status"]
    ts (ms)         =  parse(row["created_at"] or row["create_time"]) * 1000
    desc            =  ""                          # list 不带 raw，详情时再补
    tags            =  extract_tags(title)         # 从 [xxx] 【xxx】 解析

task (UI)           ←  plan row + recent runs
    id              =  plan["id"]
    name            =  plan["name"]
    enabled         =  plan["enabled"]
    sources         =  plan["sources"]
    sections        =  plan["sections"][sources[0]]   # 多源暂只取首个
    keywords        =  []                              # plan 表无该列
    freq            =  cron_to_freq(plan)
    lastRun (ms)    =  parse(runs[0]["started_at"]) * 1000
    lastCount       =  runs[0]["summary"]["saved"]
    lastOk          =  runs[0]["status"] == "success"
    spark           =  [r["summary"]["saved"] for r in runs[:7]]   # 不足 7 补 0
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request

from services.crawler.admin_usecase_factory import build_crawler_admin_usecase

from .routes_base import get_admin_user

router = APIRouter(prefix="/admin/crawler/v2/api", tags=["crawler-v2"])

# NOTE: ruff(B008) - avoid calling Body() in argument defaults.
_TASK_UPSERT_BODY = Body(default_factory=dict)


def _uc(request: Request):
    return build_crawler_admin_usecase(request)


# ---------------------------------------------------------------------------
# Project envelope helpers
# ---------------------------------------------------------------------------

# 项目级 envelope 中间件（core/middleware/response_envelope.py）会保留
# {"success": bool, "data": ..., "error": ...} 形状（_looks_like_envelope）
# 这样 BFF 才能控制 ok=False 时的 code/message 不丢失。


def ok_envelope(data: Any = None) -> dict[str, Any]:
    return {"success": True, "data": data, "error": None}


def err_envelope(code: str, message: str, *, details: dict[str, Any] | None = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if details:
        err["details"] = details
    return {"success": False, "data": None, "error": err}


def _unwrap_uc(resp: dict[str, Any] | None) -> tuple[bool, Any, dict[str, Any]]:
    """把 ``CrawlerAdminUsecase`` 的 ``{ok, data, meta, error}`` 拆开。

    返回 ``(ok, data, error)``。``error`` 形状已与 envelope 对齐。
    """

    if not isinstance(resp, dict):
        return False, None, {"code": "INVALID_RESPONSE", "message": "响应格式异常"}
    if resp.get("ok") is False:
        err = resp.get("error") if isinstance(resp.get("error"), dict) else {}
        code = str(resp.get("code") or err.get("code") or "ERROR")
        message = str(resp.get("message") or err.get("message") or "操作失败")
        return False, None, {"code": code, "message": message}
    data = resp.get("data") if "data" in resp else resp
    return True, data, {}


# ---------------------------------------------------------------------------
# Posters helpers
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"[\[【]([^\]】]{1,8})[\]】]")


def _extract_tags(title: str) -> list[str]:
    if not title:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for m in _TAG_RE.findall(title):
        token = (m or "").strip()
        if not token or len(token) > 8:
            continue
        if token in seen:
            continue
        seen.add(token)
        out.append(token)
        if len(out) >= 6:
            break
    return out


def _to_ms_ts(value: Any) -> int:
    """ISO 时间字符串 / datetime 转毫秒时间戳；无时区 DB 时间按 UTC 解释。"""

    if value is None:
        return 0
    if isinstance(value, datetime):
        try:
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return int(value.timestamp() * 1000)
        except (OverflowError, OSError, ValueError):
            return 0
    s = str(value).strip()
    if not s:
        return 0
    s = s.replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    except ValueError:
        return 0


def _normalize_status(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    if s in ("delivered", "failed"):
        return s
    if s in ("", "undelivered", "new", "pending"):
        return "new"
    return s


def _to_poster(row: dict[str, Any]) -> dict[str, Any]:
    title = str(row.get("title") or "")
    return {
        "id": row.get("id"),
        "tid": row.get("tid") if "tid" in row else row.get("id"),
        "title": title,
        "source": row.get("source") or row.get("website") or "",
        "section": row.get("section") or row.get("category") or "",
        "cover": row.get("cover_url") or "",
        "link": row.get("detail_url") or "",
        "status": _normalize_status(row.get("status")),
        "ts": _to_ms_ts(row.get("created_at") or row.get("create_time")),
        "desc": "",  # list 不带 raw，未来通过详情接口补
        "tags": _extract_tags(title),
    }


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
    if not sources:
        seen: set[str] = set()
        out: list[str] = []
        for arr in sections.values():
            for s in arr or []:
                if s and s not in seen:
                    seen.add(s)
                    out.append(s)
        return out
    primary = sources[0]
    return list(sections.get(primary) or [])


def _summary_saved(summary: Any) -> int:
    if isinstance(summary, dict):
        return int(summary.get("saved") or 0)
    if isinstance(summary, str) and summary:
        try:
            obj = json.loads(summary)
            if isinstance(obj, dict):
                return int(obj.get("saved") or 0)
        except (ValueError, TypeError):
            pass
    return 0


def _to_task(plan: dict[str, Any], runs: list[dict[str, Any]] | None) -> dict[str, Any]:
    runs = runs or []
    last = runs[0] if runs else None
    spark = [_summary_saved(r.get("summary")) for r in runs[:7]]
    while len(spark) < 7:
        spark.insert(0, 0)
    return {
        "id": str(plan.get("id") or ""),
        "name": str(plan.get("name") or ""),
        "enabled": bool(plan.get("enabled", True)),
        "sources": list(plan.get("sources") or []),
        "sections": _flatten_sections(plan),
        "keywords": [],
        "freq": _cron_to_freq(bool(plan.get("cron_enabled")), str(plan.get("cron_expr") or "")),
        "lastRun": _to_ms_ts(last.get("started_at")) if last else None,
        "lastCount": _summary_saved(last.get("summary")) if last else 0,
        "lastOk": (last.get("status") == "success") if last else True,
        "spark": list(reversed(spark)),
    }


def _payload_to_plan(body: dict[str, Any]) -> dict[str, Any]:
    sources = body.get("sources") or []
    sections_arr = body.get("sections") or []
    sections_map: dict[str, list[str]] = {}
    if sources and isinstance(sections_arr, list):
        sections_map[str(sources[0])] = list(sections_arr)
    cron_enabled, cron_expr = _freq_to_cron(str(body.get("freq") or "manual"))
    return {
        "name": str(body.get("name") or "").strip() or "未命名计划",
        "enabled": bool(body.get("enabled", True)),
        "sources": list(sources),
        "sections": sections_map,
        "discover_mode": "stop_tid",
        "page_limit": 9,
        "cron_enabled": cron_enabled,
        "cron_expr": cron_expr,
    }


# ---------------------------------------------------------------------------
# Posters endpoints
# ---------------------------------------------------------------------------


@router.get("/posters")
async def list_posters(
    request: Request,
    limit: int = 200,
    offset: int = 0,
    q: str = "",
    source: str = "",
    section: str = "",
    status: str = "",
    range: str = "all",
    sort: str = "newest",
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    """海报列表：UI ``Posters.list()`` 不传分页参数，BFF 默认拉一大页。"""

    status_be = ""
    s = (status or "").strip().lower()
    if s == "delivered":
        status_be = "delivered"
    elif s == "failed":
        status_be = "failed"
    elif s == "new":
        status_be = "undelivered"

    resp = await _uc(request).items(
        limit=limit,
        offset=offset,
        q=q,
        source=source,
        section=section,
        status=status_be,
        range=range,
        sort=sort,
    )
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    rows = (data or {}).get("rows") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    return ok_envelope([_to_poster(r) for r in (rows or [])])


@router.post("/posters/refresh")
async def refresh_posters(
    request: Request,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    """与 ``GET /posters`` 同语义，纯重新拉取最新一页。"""

    resp = await _uc(request).items(limit=200)
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    rows = (data or {}).get("rows") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    return ok_envelope([_to_poster(r) for r in (rows or [])])


def _resolve_default_deliver_target() -> tuple[str, str] | None:
    """读取默认投递目标 (deliver_to, save_path)；都未配置时返回 None。"""

    try:
        from crawler.config import load_crawler_config

        c = load_crawler_config()
    except Exception:
        return None

    d115_enabled = bool(getattr(c, "deliver_115_enabled", False))
    d115_path = str(getattr(c, "deliver_115_save_path", "") or "").strip()
    cd2_enabled = bool(getattr(c, "deliver_cd2_enabled", False))
    cd2_path = str(getattr(c, "deliver_cd2_save_path", "") or "").strip()

    if d115_enabled and d115_path:
        return ("115", d115_path)
    if cd2_enabled and cd2_path:
        return ("cd2", cd2_path)
    if d115_path:
        return ("115", d115_path)
    if cd2_path:
        return ("cd2", cd2_path)
    return None


@router.post("/posters/deliver")
async def deliver_poster(
    request: Request,
    id: int = Query(..., description="article tid"),
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    """投递海报：UI 端只传 id（query），BFF 注入默认 deliver_to / save_path。"""

    target = _resolve_default_deliver_target()
    if target is None:
        return err_envelope(
            "MISSING_SAVE_PATH",
            "请先在配置中设置 115/CD2 默认保存路径，再使用一键投递。",
        )
    deliver_to, save_path = target
    resp = await _uc(request).deliver_item(
        item_id=int(id),
        body={"deliver_to": deliver_to, "save_path": save_path},
    )
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return ok_envelope({"id": id, "deliver_to": deliver_to, "result": data})


# ---------------------------------------------------------------------------
# Tasks endpoints
# ---------------------------------------------------------------------------


async def _gather_tasks(request: Request) -> tuple[bool, list[dict[str, Any]] | None, dict[str, Any]]:
    plans_resp = await _uc(request).list_plans()
    ok, plans_data, error = _unwrap_uc(plans_resp)
    if not ok:
        return False, None, error
    plans = list((plans_data or {}).get("plans") or [])

    out: list[dict[str, Any]] = []
    uc = _uc(request)
    for plan in plans:
        plan_id = str(plan.get("id") or "")
        runs: list[dict[str, Any]] = []
        if plan_id:
            try:
                runs_resp = await uc.list_runs(plan_id=plan_id, limit=7, offset=0)
                ok_r, runs_data, _ = _unwrap_uc(runs_resp)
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
    return ok_envelope(tasks or [])


async def _task_by_plan_id(request: Request, plan_id: str) -> dict[str, Any]:
    plans_resp = await _uc(request).list_plans()
    _, plans_data, _ = _unwrap_uc(plans_resp)
    plans = list((plans_data or {}).get("plans") or [])
    plan = next((p for p in plans if str(p.get("id") or "") == plan_id), {})
    if not plan:
        return {}
    try:
        runs_resp = await _uc(request).list_runs(plan_id=plan_id, limit=7, offset=0)
        _, runs_data, _ = _unwrap_uc(runs_resp)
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
    plan_body = _payload_to_plan(body)
    if plan_id:
        resp = await _uc(request).update_plan(plan_id, plan_body)
    else:
        resp = await _uc(request).create_plan(plan_body)
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    plan = (data or {}).get("plan") or {}
    new_id = plan_id or str(plan.get("id") or "")
    if new_id:
        return ok_envelope(await _task_by_plan_id(request, new_id))
    return ok_envelope(_to_task(plan, []))


@router.post("/tasks/remove")
async def remove_task(
    request: Request,
    id: str = Query(...),
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await _uc(request).delete_plan(id)
    ok, _, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return ok_envelope({"id": id})


@router.post("/tasks/toggle")
async def toggle_task(
    request: Request,
    id: str = Query(...),
    enabled: bool = Query(...),
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await _uc(request).update_plan(id, {"enabled": bool(enabled)})
    ok, _, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return ok_envelope(await _task_by_plan_id(request, id))


@router.post("/tasks/run")
async def run_task(
    request: Request,
    id: str = Query(...),
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await _uc(request).run_plan_once(plan_id=id)
    ok, _, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    task = await _task_by_plan_id(request, id)
    return ok_envelope({"task": task, "got": int(task.get("lastCount") or 0)})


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
    resp = await _uc(request).task_dashboard(range=rng)
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return ok_envelope(data or {})


_UI_TO_DB_SOURCE = {
    "sht": "sehuatang",
    "t66y": "t66y",
    "x1080x": "x1080x",
}


@router.get("/stats/section-stock")
async def section_stock(
    request: Request,
    source: str = "sht",
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    s = (source or "sht").strip().lower()
    if s == "all":
        db_source = ""
    else:
        db_source = _UI_TO_DB_SOURCE.get(s, s)
    resp = await _uc(request).home_json(range="all", source=db_source)
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    sections = (data or {}).get("sections") or []
    return ok_envelope(
        [{"name": str(item.get("name") or ""), "value": int(item.get("count") or item.get("value") or 0)} for item in sections if isinstance(item, dict)]
    )
