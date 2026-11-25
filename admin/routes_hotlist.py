"""Admin routes: Douban hotlist subscriptions (Web Admin tab)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import unquote, urlsplit

from fastapi import BackgroundTasks
from fastapi.responses import HTMLResponse

from douban_hotlist.config_state import public_subscription as _public_subscription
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


def _poster_cache_file_exists(request: Request, web_url: str) -> bool:
    """Return whether a /poster_cache URL still points to a mounted cache file."""

    try:
        parsed = urlsplit(str(web_url))
    except Exception:
        return False
    path = unquote(parsed.path or "")
    if not path.startswith("/poster_cache/"):
        return False
    name = Path(path).name
    if not name:
        return False
    cache = getattr(getattr(request.app, "state", None), "poster_cache", None)
    cache_dir = getattr(cache, "cache_dir", None)
    if not cache_dir:
        return False
    try:
        return (Path(cache_dir) / name).is_file()
    except OSError:
        return False


def _clear_missing_poster_cache_cover(request: Request, item: dict[str, Any], raw_url: str) -> bool:
    if not raw_url.startswith("/poster_cache/"):
        return False
    if _poster_cache_file_exists(request, raw_url):
        return True
    for key in ("cover", "poster", "poster_url", "cover_url"):
        if str(item.get(key) or "").strip() == raw_url:
            item[key] = ""
    return True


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
        if not raw_url:
            return
        if _clear_missing_poster_cache_cover(request, item, raw_url):
            return
        if raw_url.startswith(("data:", "blob:")):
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


# 发现榜单冷启动：从未轮询的内置榜单无快照→无封面。
# 首屏不等待抓取：登记后台任务抓取+落库，落库经 WebSocket 把封面推给前端（异步浮现），
# 同时落库后下次访问直接命中。整体不阻塞响应。
_BUILTIN_ONDEMAND_FETCH_COUNT = 20

# 后台抓取去重：避免快速刷新页面时对同一榜单重复发起抓取。
_ondemand_inflight: set[str] = set()


def _snapshot_has_enough_covers(snapshot: Any) -> bool:
    if not isinstance(snapshot, dict):
        return False
    items = snapshot.get("last_items")
    if not isinstance(items, list) or not items:
        return False
    dict_items = [it for it in items if isinstance(it, dict)]
    required = min(3, len(dict_items))
    if required <= 0:
        return False
    cover_count = sum(1 for it in dict_items if _first_hotlist_cover_url(it))
    return cover_count >= required


async def _fetch_builtin_snapshot_on_demand(request: Request, list_key: str, list_url: str) -> None:
    """Cold-start helper: fetch + persist a snapshot for a builtin that has none (best-effort).

    Persisting triggers the snapshot WebSocket push, so the browser fills in covers
    asynchronously without blocking the initial /list response. Covers are warmed into
    /poster_cache before persisting, so both the push and later reads carry cached URLs.
    """
    try:
        from douban_hotlist.parser import compute_items_hash
        from douban_hotlist.poll_fetch import fetch_and_parse_page
        from douban_hotlist.store import update_snapshot_success
    except Exception:
        return

    try:
        result = await fetch_and_parse_page(list_key=list_key, list_url=list_url, count=_BUILTIN_ONDEMAND_FETCH_COUNT)
    except Exception as e:
        logger.warn_once(
            "热榜：内置榜单按需抓取失败，已跳过（不影响页面，下次访问将自动重试）。",
            key=f"hotlist_ondemand_fetch_failed:{list_key}",
            exc=e,
        )
        return

    items = list(getattr(result, "items", None) or []) if result else []
    if not items:
        return

    try:
        items_hash = compute_items_hash(items)
    except Exception:
        items_hash = ""
    list_title = str(getattr(result, "list_title", "") or "")

    # 落库前先把封面暖到 /poster_cache，并把改写后的 URL 写回 item，
    # 使 WS 推送与后续读取都携带缓存 URL（_cache_snapshot_covers_for_ui 原地改写 item["cover"]）。
    item_dicts = [it.to_dict() for it in items]
    await _cache_snapshot_covers_for_ui(request, {"last_items": item_dicts})
    for it, d in zip(items, item_dicts, strict=True):
        cover = d.get("cover")
        if cover:
            it.cover = str(cover)

    try:
        await asyncio.to_thread(
            update_snapshot_success,
            list_key=list_key,
            list_title=list_title,
            items=items,
            items_hash=items_hash,
        )
    except Exception as e:
        logger.warn_once(
            "热榜：内置榜单快照落库失败，本次仍可展示但未缓存（不影响页面）。",
            key=f"hotlist_ondemand_persist_failed:{list_key}",
            exc=e,
        )


async def _fill_builtin_snapshots_on_demand(
    request: Request,
    targets: list[tuple[str, str]],
) -> None:
    """Background task: concurrently fetch missing builtin snapshots (best-effort, non-blocking).

    Runs after the response is sent (FastAPI BackgroundTasks). Each successful persist emits a
    snapshot WebSocket event, so the browser fills covers in asynchronously. Dedups in-flight
    keys so rapid page refreshes don't re-fetch the same lists.
    """
    fresh = [(lk, lu) for lk, lu in targets if lk not in _ondemand_inflight]
    if not fresh:
        return
    for lk, _lu in fresh:
        _ondemand_inflight.add(lk)
    try:
        await asyncio.gather(
            *(_fetch_builtin_snapshot_on_demand(request, lk, lu) for lk, lu in fresh),
            return_exceptions=True,
        )
    finally:
        for lk, _lu in fresh:
            _ondemand_inflight.discard(lk)


async def _build_hotlist_snapshots(
    request: Request,
    *,
    subs: list[dict[str, Any]],
    builtin_lists: list[dict[str, Any]],
    get_snapshot: Any,
) -> tuple[Dict[str, Any], list[tuple[str, str]]]:
    """Collect snapshots for subscribed + builtin lists.

    Returns (snaps, ondemand) where ondemand lists builtins missing a cover that should be
    fetched in the background (caller schedules them).
    """
    snaps: Dict[str, Any] = {}
    for s in subs:
        lk = str(s.get("list_key") or "")
        if not lk:
            continue
        snapshot = await asyncio.to_thread(get_snapshot, list_key=lk)
        snaps[lk] = await _cache_snapshot_covers_for_ui(request, snapshot)

    # 发现榜单页也要展示海报：补齐内置榜单快照。
    # 已有带封面的快照直接用；缺快照或无封面的登记后台抓取（best-effort）。
    ondemand: list[tuple[str, str]] = []
    for b in builtin_lists:
        lk = str(b.get("key") or "").strip()
        if not lk or lk in snaps:
            continue
        snapshot = await asyncio.to_thread(get_snapshot, list_key=lk)
        if snapshot:
            snapshot = await _cache_snapshot_covers_for_ui(request, snapshot)
        if snapshot and _snapshot_has_enough_covers(snapshot):
            snaps[lk] = snapshot
            continue
        lu = str(b.get("url") or "").strip()
        if lu:
            ondemand.append((lk, lu))
        elif snapshot:
            snaps[lk] = snapshot
    return snaps, ondemand


def _body_chat_id(body: Dict[str, Any]) -> int:
    try:
        return int(body.get("chat_id") or 0)
    except (TypeError, ValueError):
        return 0


def _hotlist_runtime_flags(settings: Any) -> Dict[str, Any]:
    """热榜的运行配置，页面据此写文案；读法与 douban_hotlist/poller.py、poller_flow.py 一致。"""
    return {
        "hotlist_enabled": bool(getattr(settings, "HOTLIST_ENABLED", True)),
        "auto_create_enabled": bool(getattr(settings, "HOTLIST_AUTO_CREATE_SUBS", True)),
        "poll_interval_sec": int(getattr(settings, "HOTLIST_POLL_INTERVAL_SEC", 3600) or 3600),
    }


def admin_hotlist_page(request: Request, user: str = Depends(get_admin_user)):
    """订阅热榜入口 — Vue Router 接管渲染 MySubsPage / BuiltinsPage / DefaultsPage."""
    from ._spa_html import render_spa_html

    return render_spa_html(request)


for _path in ("/admin/hotlist", "/admin/hotlist/builtins", "/admin/hotlist/defaults"):
    router.add_api_route(_path, admin_hotlist_page, methods=["GET"], response_class=HTMLResponse)


@router.get("/admin/api/hotlist/list", response_class=JSONResponse)
async def admin_hotlist_json(
    request: Request,
    background_tasks: BackgroundTasks,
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

    builtin_lists = get_builtin_lists()

    snaps: Dict[str, Any] = {}
    ignores: Dict[str, int] = {}
    try:
        snaps, ondemand = await _build_hotlist_snapshots(request, subs=subs, builtin_lists=builtin_lists, get_snapshot=get_snapshot)
        if ondemand:
            # 首屏不等待：登记后台任务抓取+落库，落库经 WebSocket 把封面推给前端（异步浮现）。
            background_tasks.add_task(_fill_builtin_snapshots_on_demand, request, ondemand)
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
        "builtins": builtin_lists,
        # paused 由后端按 notify_new_items → notify_new → notify 回退链算好，页面直接用，不再自己判断
        "subscriptions": [_public_subscription(s) for s in subs],
        "snapshots": snaps,
        "ignores": ignores,
        "pref_chat_id": pref_chat_id,
        "default_rules": load_default_rules(),
        **_hotlist_runtime_flags(cur_settings),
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
    if body.get("filters") is not None and not isinstance(body.get("filters"), dict):
        raise HTTPException(status_code=400, detail="filters 必须是对象")
    # include_current：新订阅时同时按规则处理当前榜单前 N 名（0 = 只追之后上榜的）；已订阅时忽略
    return await _uc.add_subscription(chat_id=chat_id, list_url=list_url, mode=mode, filters=filters, include_current=body.get("include_current") or 0)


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
    if not isinstance(body.get("patch"), dict):
        raise HTTPException(status_code=400, detail="patch 必须是对象")
    if not chat_id or not list_key:
        raise HTTPException(status_code=400, detail="BAD_REQUEST")
    if "expected_version" not in body:
        raise HTTPException(status_code=409, detail="缺少规则版本，请刷新后重试")
    expected_version = body.get("expected_version")
    if isinstance(expected_version, bool) or not isinstance(expected_version, int) or expected_version < 0:
        raise HTTPException(status_code=409, detail="规则版本无效，请刷新后重试")
    return await _uc.patch_subscription(
        chat_id=chat_id, list_key=list_key, patch=patch, expected_version=expected_version, expected_generation=body.get("expected_generation")
    )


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
    try:
        saved = save_default_rules(rules)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="热榜默认规则保存失败") from exc
    log_ok(logger, "保存热榜默认规则成功")
    return {"ok": True, "rules": saved}
