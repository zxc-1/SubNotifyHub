"""Admin routes: Unified configuration API.

This module implements the unified config endpoints used by the *通知与推送设置*
page (templates/pages/admin_config.html + static/js/config.js).

Endpoints:
  - GET  /admin/api/config/get  : fetch all config groups and status
  - POST /admin/api/config/save : save config changes (with rollback on reload error)

The unit tests patch several symbols from this module (get_settings, load_env_file,
reload_settings, _apply_runtime_settings), so we explicitly re-export those
symbols from admin.routes_base and reference them via this module namespace.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

import core.storage as storage
from core.cache.persist_cache import kv_cache_get_json
from core.http import get_http_client
from services.admin_config.env_codec import AdminConfigEnvCodec
from services.admin_config.field_registry import (
    build_env_key_mapping,
    resolve_restart_required_keys,
)
from services.admin_config.usecases import AdminConfigUsecase
from services.cloud115 import usecases as cloud115_uc
from services.mediahelp import usecases as mediahelp_uc

from . import routes_base as _routes_base

# ---------------------------------------------------------------------------
# Router + re-exports (required by tests)
# ---------------------------------------------------------------------------

router = _routes_base.APIRouter()

Request = _routes_base.Request
Depends = _routes_base.Depends
JSONResponse = _routes_base.JSONResponse

logger = _routes_base.logger
log_fetch = _routes_base.log_fetch
log_ok = _routes_base.log_ok
log_run = _routes_base.log_run
get_trace_id = _routes_base.get_trace_id

ENV_PATH = _routes_base.ENV_PATH

get_admin_user = _routes_base.get_admin_user

# These are patched in tests; keep them as module-level symbols.
get_settings = _routes_base.get_settings
reload_settings = _routes_base.reload_settings
load_env_file = _routes_base.load_env_file
_apply_runtime_settings = _routes_base._apply_runtime_settings
_is_ui_inline_hint_text = _routes_base._is_ui_inline_hint_text
restart_required_keys = _routes_base.restart_required_keys


_field_env_key_mapping: Dict[str, Dict[str, str]] = build_env_key_mapping()
_env_codec = AdminConfigEnvCodec()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# HDHive accounts helpers (UI friendly; password never returned)
# ---------------------------------------------------------------------------


def _parse_hdhive_accounts_raw(raw: str) -> list[dict]:
    """Parse HDHIVE_ACCOUNTS raw JSON.

    - Accepts JSON list or dict.
    - Returns list[dict] (best-effort).

    Any parse error will be logged (no silent swallow).
    """

    raw0 = str(raw or "").strip()
    if not raw0:
        return []

    try:
        data = json.loads(raw0)
    except json.JSONDecodeError as e:
        logger.warn_once(
            "⚠️ HDHive 多账号解析失败：HDHIVE_ACCOUNTS 不是合法 JSON，将按未配置处理（仅支持多账号；这会导致签到无法运行）。建议：检查是否是 JSON 数组格式。",
            key="admin:hdhive_accounts_parse_error",
            配置项="HDHIVE_ACCOUNTS",
            样例=(raw0[:120] + ("…" if len(raw0) > 120 else "")),
            错误类型=type(e).__name__,
            trace_id=get_trace_id(),
            exc_info=True,
        )
        return []

    if isinstance(data, dict):
        return [data]
    if isinstance(data, list):
        bad = [x for x in data if not isinstance(x, dict)]
        if bad:
            logger.warn_once(
                "⚠️ HDHive 多账号解析：账号列表中存在非对象条目，已跳过（不影响其他账号）。建议：确保每个条目都是 {username,password,remark}。",
                key="admin:hdhive_accounts_list_item_not_object",
                配置项="HDHIVE_ACCOUNTS",
                实际条目数=len(data),
                非对象条目数=len(bad),
                trace_id=get_trace_id(),
            )
        return [x for x in data if isinstance(x, dict)]

    logger.warn_once(
        "⚠️ HDHive 多账号解析失败：HDHIVE_ACCOUNTS 的 JSON 结构不是对象/数组，将按未配置处理。建议：使用 JSON 数组，例如 [{'username': 'a', 'password': 'b'}]。",
        key="admin:hdhive_accounts_bad_shape",
        配置项="HDHIVE_ACCOUNTS",
        实际类型=type(data).__name__,
        trace_id=get_trace_id(),
    )
    return []


def _hdhive_accounts_for_ui(settings: Any) -> list[dict]:
    """Return HDHive accounts for UI rendering (never include password)."""

    raw = str(getattr(settings, "HDHIVE_ACCOUNTS", "") or "")
    items = _parse_hdhive_accounts_raw(raw)
    out: list[dict] = []
    for it in items:
        u = str(it.get("username") or it.get("user") or "").strip()
        if not u:
            logger.warn_once(
                "⚠️ HDHive 多账号解析：发现缺少用户名的账号条目，已跳过。建议：每个条目必须包含 username 字段。",
                key="admin:hdhive_accounts_missing_username_ui",
                配置项="HDHIVE_ACCOUNTS",
                trace_id=get_trace_id(),
            )
            continue
        remark = str(it.get("remark") or it.get("note") or "").strip()
        p = str(it.get("password") or it.get("pass") or "").strip()
        item = {"username": u, "remark": remark, "has_password": bool(p)}
        try:
            lc = kv_cache_get_json(f"hdhive:checkin:last:{u}")
        except Exception as e:
            logger.detail(f"读取 HDHive 最近签到缓存失败（按未签到处理） - 用户名={u}, 原因={type(e).__name__}")
            lc = None
        if isinstance(lc, dict) and lc:
            # best-effort: include last check-in info for UI
            item["last_checkin"] = lc
        out.append(item)
    return out


def _merge_hdhive_accounts(*, old_raw: str, incoming: Any, user: str = "") -> Optional[str]:
    """Merge UI accounts payload into stored HDHIVE_ACCOUNTS.

    UI payload shape (recommended):
      - list[dict] with fields: username, remark(optional), password(optional)

    Merge rules:
      - username is the identity key
      - if incoming.password is empty/missing: keep old password (if exists)
      - if after merge an account still has no password: drop it and log warning
      - if incoming list is empty: store []（清空账号列表=禁用签到）

    This function logs any abnormal situation (no silent swallow).
    """

    old_items = _parse_hdhive_accounts_raw(old_raw)
    old_map: dict[str, dict[str, str]] = {}
    for it in old_items:
        u = str(it.get("username") or it.get("user") or "").strip()
        if not u:
            continue
        old_map[u] = {
            "password": str(it.get("password") or it.get("pass") or "").strip(),
            "remark": str(it.get("remark") or it.get("note") or "").strip(),
        }

    # Accept dict as a convenience (treat as single item)
    if isinstance(incoming, dict):
        incoming_items = [incoming]
    elif isinstance(incoming, list):
        incoming_items = incoming
    elif incoming is None:
        incoming_items = []
    else:
        logger.warn(
            "⚠️ 保存 HDHive 多账号失败：提交的数据结构不正确，将忽略本次多账号更新。建议：刷新页面后重试。",
            用户=user or None,
            实际类型=type(incoming).__name__,
            trace_id=get_trace_id(),
        )
        return str(old_raw or "").strip() or None

    if len(incoming_items) == 0:
        # Clear accounts -> disable all accounts
        return "[]"

    out: list[dict] = []
    seen: set[str] = set()

    for it in incoming_items:
        if not isinstance(it, dict):
            logger.warn_once(
                "⚠️ 保存 HDHive 多账号：发现非对象条目，已跳过。建议：检查导入/编辑数据格式。",
                key="admin:hdhive_accounts_item_not_dict",
                trace_id=get_trace_id(),
                实际类型=type(it).__name__,
            )
            continue
        u = str(it.get("username") or "").strip()
        if not u:
            logger.warn_once(
                "⚠️ 保存 HDHive 多账号：发现缺少用户名的条目，已跳过。建议：每个账号必须填写用户名。",
                key="admin:hdhive_accounts_missing_username",
                trace_id=get_trace_id(),
            )
            continue
        if u in seen:
            logger.warn_once(
                "⚠️ 保存 HDHive 多账号：发现重复用户名条目，将保留第一条并忽略后续重复。建议：检查是否重复导入/粘贴；如确实需要多账号请确保用户名唯一。",
                key="admin:hdhive_accounts_duplicate_username",
                用户名=u,
                trace_id=get_trace_id(),
            )
            continue
        seen.add(u)

        remark = str(it.get("remark") or "").strip()
        new_p = str(it.get("password") or "").strip()
        if not new_p:
            new_p = str((old_map.get(u) or {}).get("password") or "").strip()

        if not new_p:
            logger.warn(
                "⚠️ 保存 HDHive 多账号：账号缺少密码，已跳过该账号（避免运行时签到失败）。建议：编辑账号补充密码后再保存。",
                用户=user or None,
                用户名=u,
                trace_id=get_trace_id(),
            )
            continue

        out.append({"username": u, "password": new_p, "remark": remark})

    if not out:
        logger.fail(
            "❌ 保存 HDHive 多账号失败：提交的账号列表全部无效（可能缺少用户名/密码），已保持原多账号配置不变。建议：检查每个账号是否都有用户名+密码后再保存。",
            用户=user or None,
            trace_id=get_trace_id(),
        )
        return str(old_raw or "").strip()

    return json.dumps(out, ensure_ascii=False)


async def _fetch_hdhive_next_run() -> dict[str, Any] | None:
    from core.cache.persist_cache import kv_cache_get_json_async

    schedule = await kv_cache_get_json_async("hdhive:checkin:schedule")
    return schedule if isinstance(schedule, dict) else None


def _build_admin_config_usecase() -> AdminConfigUsecase:
    return AdminConfigUsecase(
        settings_provider=get_settings,
        next_run_fetcher=_fetch_hdhive_next_run,
        env_loader=lambda: load_env_file(ENV_PATH) or {},
        env_updater=lambda changes, verify: storage.update_env_file(changes, verify=verify),
        reload_settings_fn=reload_settings,
        runtime_applicator=_apply_runtime_settings,
        config_projection_overrides={"hdhive": {"hdhive_accounts": _hdhive_accounts_for_ui}},
        config_key_mapping=_field_env_key_mapping,
        codec=_env_codec,
        inline_hint_checker=_is_ui_inline_hint_text,
        hdhive_merger=_merge_hdhive_accounts,
        restart_keys_resolver=resolve_restart_required_keys,
        env_path=ENV_PATH,
        route_logger=logger,
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/admin/api/config/get", response_class=JSONResponse)
async def admin_config_all(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """Return all configuration data in a unified response."""
    data = await _build_admin_config_usecase().build_unified_config()
    return {"ok": True, **data}


@router.post("/admin/api/config/save", response_class=JSONResponse)
async def save_admin_config(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """Persist unified config changes into .env and hot-reload runtime."""

    try:
        payload = await request.json()
    except ValueError as e:
        raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象") from e
    if not isinstance(payload, dict):
        raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    return await _build_admin_config_usecase().save_unified_config(payload, app=getattr(request, "app", None), user=user)


# Backward-compatible alias (older code might still import this name).
admin_config_save = save_admin_config


@router.post("/admin/api/config/test/emby", response_class=JSONResponse)
async def test_emby_connection(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    try:
        payload = await request.json()
    except ValueError as e:
        raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象") from e
    if not isinstance(payload, dict):
        raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    body = payload
    url = str(body.get("url") or "").strip().rstrip("/")
    key = str(body.get("key") or "").strip()
    if not url or not key:
        raise _routes_base.HTTPException(status_code=400, detail="缺少参数: url/key")

    client = await get_http_client()
    users_resp = await client.get(f"{url}/Users", params={"api_key": key}, timeout=12.0)
    if users_resp.status_code != 200:
        raise _routes_base.HTTPException(status_code=502, detail=f"Emby 用户接口异常: HTTP {users_resp.status_code}")
    users = users_resp.json() or []
    first_user = users[0] if isinstance(users, list) and users else {}

    info_resp = await client.get(f"{url}/System/Info/Public", params={"api_key": key}, timeout=12.0)
    if info_resp.status_code != 200:
        raise _routes_base.HTTPException(status_code=502, detail=f"Emby 信息接口异常: HTTP {info_resp.status_code}")
    info = info_resp.json() or {}

    return {
        "uid": first_user.get("Id") or "",
        "user": first_user.get("Name") or user,
        "server": {
            "server_name": info.get("ServerName") or "",
            "version": info.get("Version") or "",
            "id": info.get("Id") or "",
        },
    }


@router.get("/admin/api/config/test/cloud115", response_class=JSONResponse)
async def config_test_cloud115(user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    return await cloud115_uc.test_cookie()


@router.get("/admin/api/config/test/mediahelp", response_class=JSONResponse)
async def config_test_mediahelp(user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    return await mediahelp_uc.test()
