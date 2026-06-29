"""Admin routes: Douban hotlist subscriptions (Web Admin tab)."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

from fastapi.responses import HTMLResponse

from douban_hotlist.default_rules_store import load_default_rules, save_default_rules
from services.hotlist.usecases import HotlistUsecase

from . import routes_base as _routes_base

router = _routes_base.APIRouter()

Request = _routes_base.Request
JSONResponse = _routes_base.JSONResponse
Depends = _routes_base.Depends
HTTPException = _routes_base.HTTPException

get_admin_user = _routes_base.get_admin_user
log_fetch = _routes_base.log_fetch
log_run = _routes_base.log_run
log_ok = _routes_base.log_ok
logger = _routes_base.logger

_uc = HotlistUsecase()


async def _read_json_object(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="INVALID_JSON") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="JSON_OBJECT_REQUIRED")
    return body


def _first_hotlist_cover_url(item: dict[str, Any]) -> str:
    for key in ("cover", "poster", "poster_url", "cover_url"):
        value = str(item.get(key) or "").strip()
        if value:
            return value
    return ""


async def _cache_snapshot_covers_for_ui(request: Request, snapshot: Any) -> Any:
    """Rewrite hotlist item covers to local /poster_cache URLs for browser UI."""

    if not isinstance(snapshot, dict):
        return snapshot
    items = snapshot.get("last_items")
    if not isinstance(items, list) or not items:
        return snapshot

    cache = getattr(getattr(request.app, "state", None), "poster_cache", None)
    cache_remote_url = getattr(cache, "cache_remote_url", None)
    if not callable(cache_remote_url):
        return snapshot

    async def _rewrite(item: Any) -> None:
        if not isinstance(item, dict):
            return
        raw_url = _first_hotlist_cover_url(item)
        if not raw_url or raw_url.startswith(("/poster_cache/", "data:", "blob:")):
            return
        try:
            cached = await cache_remote_url(raw_url)
        except Exception as e:
            logger.warn_once("热榜：海报缓存失败，已保留原始封面 URL，不影响展示。", key="hotlist_poster_cache_failed", exc=e)
            return
        if cached:
            item["cover"] = str(cached)

    await asyncio.gather(*(_rewrite(item) for item in items))
    return snapshot


def _body_chat_id(body: Dict[str, Any]) -> int:
    try:
        return int(body.get("chat_id") or 0)
    except (TypeError, ValueError):
        return 0


def admin_hotlist_page(request: Request, user: str = Depends(get_admin_user)):
    """订阅热榜入口 — Vue Router 接管渲染 MySubsPage / BuiltinsPage / DefaultsPage."""
    from ._spa_html import render_spa_html

    return render_spa_html(request)


for _path in ("/admin/hotlist", "/admin/hotlist/builtins", "/admin/hotlist/defaults"):
    router.add_api_route(_path, admin_hotlist_page, methods=["GET"], response_class=HTMLResponse)


@router.get("/admin/api/hotlist/list", response_class=JSONResponse)
async def admin_hotlist_json(
    request: Request,
    user: str = Depends(get_admin_user),
    chat_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Return hotlist admin data: builtins + subscriptions + snapshots."""
    log_fetch(logger, "获取热榜订阅列表")
    try:
        from douban_hotlist.builtins import get_builtin_lists
        from douban_hotlist.store import count_ignores_bulk, get_snapshot, list_subscriptions
        from settings import get_settings
    except Exception as e:
        logger.fail("热榜：模块导入失败（将返回错误）。建议：请查看 traceback 定位原因并修复后重试；如是升级引入请考虑回滚。", exc=e)
        raise HTTPException(status_code=500, detail="IMPORT_FAILED") from e

    cur_settings = get_settings()
    pref_chat_id = getattr(cur_settings, "TG_CHAT_ID", "") or ""

    degraded = False
    degraded_reason = ""
    subs: list[dict[str, Any]] = []
    try:
        subs = await asyncio.to_thread(list_subscriptions, chat_id=chat_id)
    except Exception as e:
        degraded = True
        degraded_reason = "热榜数据源暂不可用，已降级返回空列表。请检查 SQLite 路径与权限后重试。"
        logger.warn_once(
            "热榜：加载订阅列表失败（已降级为空列表）。建议：请检查 TG_BOT_DB_PATH/SQLite 文件权限与磁盘状态。",
            key=f"hotlist_list_subscriptions_degraded:{int(chat_id or 0)}",
            chat_id=int(chat_id or 0),
            detail=str(e),
            exc=e,
        )

    snaps: Dict[str, Any] = {}
    ignores: Dict[str, int] = {}
    try:
        for s in subs:
            lk = str(s.get("list_key") or "")
            if not lk:
                continue
            snapshot = await asyncio.to_thread(get_snapshot, list_key=lk)
            snaps[lk] = await _cache_snapshot_covers_for_ui(request, snapshot)
        pairs = [
            (int(s.get("chat_id") or 0), str(s.get("list_key") or "").strip())
            for s in subs
            if int(s.get("chat_id") or 0) and str(s.get("list_key") or "").strip()
        ]
        ignores = await asyncio.to_thread(count_ignores_bulk, pairs=pairs)
    except Exception as e:
        degraded = True
        if not degraded_reason:
            degraded_reason = "热榜快照/忽略数加载失败，已返回基础数据。"
        # best-effort: allow UI to render without these enrichments
        logger.warn_once("热榜：快照/忽略数补充失败（已忽略）。", exc=e)

    log_ok(logger, "获取热榜订阅列表成功")
    payload: Dict[str, Any] = {
        "builtins": get_builtin_lists(),
        "subscriptions": subs,
        "snapshots": snaps,
        "ignores": ignores,
        "pref_chat_id": pref_chat_id,
        "default_rules": load_default_rules(),
    }
    if degraded:
        payload["degraded"] = True
        payload["detail"] = degraded_reason or "热榜数据降级返回"
    return payload


@router.post("/admin/api/hotlist/add", response_class=JSONResponse)
async def admin_hotlist_add(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    body = await _read_json_object(request)
    chat_id = _body_chat_id(body)
    if not chat_id:
        raise HTTPException(status_code=400, detail="BAD_REQUEST: missing chat_id")
    list_url = str(body.get("url") or body.get("list_url") or body.get("list_key") or "")
    mode = str(body.get("mode") or "incremental")
    filters = body.get("filters") if isinstance(body.get("filters"), dict) else None
    return await _uc.add_subscription(chat_id=chat_id, list_url=list_url, mode=mode, filters=filters)


@router.post("/admin/api/hotlist/delete", response_class=JSONResponse)
async def admin_hotlist_delete(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    body = await _read_json_object(request)
    chat_id = _body_chat_id(body)
    list_key = str(body.get("list_key") or body.get("url") or "")
    if not chat_id or not list_key:
        raise HTTPException(status_code=400, detail="BAD_REQUEST")
    return await _uc.delete_subscription(chat_id=chat_id, list_key=list_key)


@router.post("/admin/api/hotlist/patch", response_class=JSONResponse)
async def admin_hotlist_patch(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    body = await _read_json_object(request)
    chat_id = _body_chat_id(body)
    list_key = str(body.get("list_key") or "")
    patch = body.get("patch") if isinstance(body.get("patch"), dict) else {}
    if not chat_id or not list_key:
        raise HTTPException(status_code=400, detail="BAD_REQUEST")
    return await _uc.patch_subscription(chat_id=chat_id, list_key=list_key, patch=patch)


@router.post("/admin/api/hotlist/backfill-next", response_class=JSONResponse)
async def admin_hotlist_backfill_next(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    body = await _read_json_object(request)
    chat_id = _body_chat_id(body)
    list_key = str(body.get("list_key") or "")
    if not chat_id or not list_key:
        raise HTTPException(status_code=400, detail="BAD_REQUEST")
    return await _uc.backfill_next(chat_id=chat_id, list_key=list_key)


@router.get("/admin/api/hotlist/default-rules", response_class=JSONResponse)
async def admin_hotlist_default_rules(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """Return global default rules used as the template for new subscriptions."""
    log_fetch(logger, "获取热榜默认规则")
    return {"rules": load_default_rules()}


@router.put("/admin/api/hotlist/default-rules", response_class=JSONResponse)
async def admin_hotlist_default_rules_save(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    body = await _read_json_object(request)
    rules = body.get("rules") if isinstance(body, dict) else {}
    saved = save_default_rules(rules if isinstance(rules, dict) else {})
    log_ok(logger, "保存热榜默认规则成功")
    return {"ok": True, "rules": saved}
