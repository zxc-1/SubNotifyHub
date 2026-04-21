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

from typing import Any, Dict

import core.storage as storage
from core.http import get_http_client
from services.admin_config.env_codec import AdminConfigEnvCodec
from services.admin_config.field_registry import (
    build_env_key_mapping,
    resolve_restart_required_keys,
)
from services.admin_config.hdhive_accounts import merge_hdhive_accounts
from services.admin_config.schema import build_default_projection_overrides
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
        config_projection_overrides=build_default_projection_overrides(),
        config_key_mapping=_field_env_key_mapping,
        codec=_env_codec,
        inline_hint_checker=_is_ui_inline_hint_text,
        hdhive_merger=merge_hdhive_accounts,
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
