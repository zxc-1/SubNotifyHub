"""Admin routes: Unified configuration API.

This module implements the unified config endpoints used by the *通知与推送设置*
page (templates/pages/admin_config.html + static/admin_config/src/main.js).

Endpoints:
  - GET  /admin/api/config/get  : fetch all config groups
  - POST /admin/api/config/save : save config changes (with rollback on reload error)

The unit tests patch several symbols from this module (get_settings, load_env_file,
reload_settings, _apply_runtime_settings), so we explicitly re-export those
symbols from admin.routes_base and reference them via this module namespace.
"""

from __future__ import annotations

from typing import Any, Dict

import core.storage as storage
from core.http import get_http_client
from core.webhook_security import get_proxy_header_hint, proxy_header_hint_text
from services.admin_config.env_codec import AdminConfigEnvCodec
from services.admin_config.field_registry import (
    build_env_key_mapping,
    resolve_restart_required_keys,
)
from services.admin_config.hdhive_accounts import merge_hdhive_accounts
from services.admin_config.schema import build_default_async_projection_overrides
from services.admin_config.usecases import AdminConfigUsecase
from services.cloud115 import usecases as cloud115_uc
from services.dedup import bootstrap as dedup_bootstrap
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


def _should_reset_dedup_clients(changed_keys: list[str]) -> bool:
    for key in changed_keys or []:
        key0 = str(key or "").strip().upper()
        if key0.startswith("CLOUD115_") or key0.startswith("NETDISK_RAPID_") or key0.startswith("EMBY_"):
            return True
    return False


async def _post_apply_config_hook(app: Any | None, changed_keys: list[str]) -> None:
    if _should_reset_dedup_clients(changed_keys):
        state = getattr(app, "state", None) if app is not None else None
        if state is not None:
            state.dedup_clean_runtime = None
        runtime = dedup_bootstrap.reset_clients()
        if state is not None and runtime is not None:
            state.dedup_clean_runtime = runtime


def _build_admin_config_usecase() -> AdminConfigUsecase:
    return AdminConfigUsecase(
        settings_provider=get_settings,
        next_run_fetcher=_fetch_hdhive_next_run,
        env_loader=lambda: load_env_file(ENV_PATH) or {},
        # 密钥丢了时要拿到原因显示在配置页，所以让它抛出来，不只返回 False
        env_updater=lambda changes, verify: storage.update_env_file(changes, verify=verify, raise_secret_errors=True),
        reload_settings_fn=reload_settings,
        runtime_applicator=_apply_runtime_settings,
        post_apply_hook=_post_apply_config_hook,
        async_config_projection_overrides=build_default_async_projection_overrides(),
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


def _is_encrypted_envelope(obj: Any) -> bool:
    return isinstance(obj, dict) and obj.get("alg") == "AES-256-GCM" and "ciphertext" in obj


@router.post("/admin/api/config/export", response_class=JSONResponse)
async def export_admin_config(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """导出配置。

    body: {"include_secrets": bool, "passphrase"?: str}
    - include_secrets=true 时必须带非空 passphrase，否则 400：明文密钥不能裸落地。
    - 提供 passphrase 时用 AES-256-GCM 口令加密整个信封后返回（encrypted=true）。
    """
    try:
        body = await request.json()
    except ValueError as e:
        raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象") from e
    if not isinstance(body, dict):
        raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象")

    include_secrets = bool(body.get("include_secrets"))
    passphrase = str(body.get("passphrase") or "")
    if include_secrets and not passphrase.strip():
        raise _routes_base.HTTPException(status_code=400, detail="含密钥导出必须设置口令")

    envelope = await _build_admin_config_usecase().export_config(include_secrets=include_secrets)
    # export_config 返回 {"ok": True, "meta": ..., "config": ...}；剥掉 ok 只留可迁移的信封。
    payload = {"meta": envelope["meta"], "config": envelope["config"]}

    if passphrase:
        from services.admin_config.secret_box import encrypt_json

        return {"ok": True, "encrypted": True, "payload": encrypt_json(payload, passphrase)}
    return {"ok": True, "encrypted": False, "payload": payload}


@router.post("/admin/api/config/import", response_class=JSONResponse)
async def import_admin_config(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """导入配置并落库热重载。

    body: {"file": <信封或加密信封>, "passphrase"?: str}
    - file 为 AES-256-GCM 加密信封时，用 passphrase 解密后再导入。
    - file 为明文信封时直接导入（需 meta.kind=config-export）。
    """
    try:
        body = await request.json()
    except ValueError as e:
        raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象") from e
    if not isinstance(body, dict):
        raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象")

    file_obj = body.get("file")
    passphrase = str(body.get("passphrase") or "")

    if _is_encrypted_envelope(file_obj):
        from services.admin_config.secret_box import BadPassphraseError, decrypt_json

        if not passphrase:
            raise _routes_base.HTTPException(status_code=400, detail="该文件已加密，请提供口令")
        try:
            file_obj = decrypt_json(file_obj, passphrase)
        except BadPassphraseError as e:
            raise _routes_base.HTTPException(status_code=400, detail="口令错误或文件已损坏/被篡改") from e

    if not isinstance(file_obj, dict):
        raise _routes_base.HTTPException(status_code=400, detail="无效的配置导出文件")

    try:
        return await _build_admin_config_usecase().import_config(file_obj, app=getattr(request, "app", None), user=user)
    except ValueError as e:
        raise _routes_base.HTTPException(status_code=400, detail=str(e)) from e


def _emby_json_or_502(response: Any, *, label: str) -> Any:
    try:
        return response.json()
    except ValueError as e:
        raise _routes_base.HTTPException(status_code=502, detail=f"Emby {label}响应不是有效 JSON") from e


def _is_masked_secret_value(value: str) -> bool:
    s = str(value or "").strip()
    return s == "__SECRET_UNCHANGED__" or "*" in s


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
    settings = get_settings()
    if not url:
        url = str(getattr(settings, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
    if _is_masked_secret_value(key):
        key = ""
    if not key:
        key = str(getattr(settings, "EMBY_API_KEY", "") or "").strip()
    if not url or not key:
        raise _routes_base.HTTPException(status_code=400, detail="缺少参数: url/key")

    # 把网络层异常归一成 502，避免直接冒到 FastAPI 默认 500 + traceback。
    # 兼容性：
    #   - httpx.RequestError 覆盖 ConnectError / ReadError / TimeoutException 等所有 httpx 子类。
    #   - asyncio.TimeoutError 在 Py 3.11+ 已是 builtin TimeoutError 别名（builtin TimeoutError ⊂ OSError），
    #     在 3.10- 是独立类（不属于 OSError），所以三者都列；同时显式补 builtin TimeoutError 让意图直观。
    import asyncio as _asyncio

    import httpx as _httpx

    _NETWORK_ERRORS: tuple[type[BaseException], ...] = (
        _httpx.RequestError,
        _asyncio.TimeoutError,
        TimeoutError,
        OSError,
    )

    client = await get_http_client()
    try:
        users_resp = await client.get(f"{url}/Users", params={"api_key": key}, timeout=12.0)
    except _NETWORK_ERRORS as e:
        raise _routes_base.HTTPException(
            status_code=502,
            detail=f"Emby 不可达: {type(e).__name__}",
        ) from e
    if users_resp.status_code != 200:
        raise _routes_base.HTTPException(status_code=502, detail=f"Emby 用户接口异常: HTTP {users_resp.status_code}")
    users = _emby_json_or_502(users_resp, label="用户接口") or []
    first_user = users[0] if isinstance(users, list) and users else {}

    try:
        info_resp = await client.get(f"{url}/System/Info/Public", params={"api_key": key}, timeout=12.0)
    except _NETWORK_ERRORS as e:
        raise _routes_base.HTTPException(
            status_code=502,
            detail=f"Emby 不可达: {type(e).__name__}",
        ) from e
    if info_resp.status_code != 200:
        raise _routes_base.HTTPException(status_code=502, detail=f"Emby 信息接口异常: HTTP {info_resp.status_code}")
    info = _emby_json_or_502(info_resp, label="信息接口") or {}

    return {
        "uid": first_user.get("Id") or "",
        "user": first_user.get("Name") or user,
        "server": {
            "server_name": info.get("ServerName") or "",
            "version": info.get("Version") or "",
            "id": info.get("Id") or "",
        },
    }


def _tmdb_rejected_key_detail(key: str) -> str:
    if key.startswith("eyJ"):
        return "TMDB 拒绝了这个 Key：它以 eyJ 开头，是 v4 读取令牌；这里要填 v3 API Key（TMDB 设置 → API 页面里较短的那串）"
    return "TMDB 拒绝了这个 Key：API Key 无效或已被停用，请到 TMDB 设置 → API 页面核对 v3 API Key"


@router.post("/admin/api/config/test/tmdb", response_class=JSONResponse)
async def test_tmdb_connection(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """用 GET /3/authentication 校验 v3 API Key；直接发请求，不走带缓存的 TMDB 网关，结果反映这一刻的 Key。"""
    try:
        payload = await request.json()
    except ValueError as e:
        raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象") from e
    if not isinstance(payload, dict):
        raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    key = str(payload.get("key") or "").strip()
    if not key or _is_masked_secret_value(key):
        key = str(getattr(get_settings(), "TMDB_API_KEY", "") or "").strip()
    if not key:
        raise _routes_base.HTTPException(status_code=400, detail="未配置 TMDB_API_KEY（TMDB v3 API Key）")

    import asyncio as _asyncio

    import httpx as _httpx

    from settings.urls import get_tmdb_api_url

    client = await get_http_client()
    try:
        resp = await client.get(get_tmdb_api_url("/authentication"), params={"api_key": key}, timeout=10.0)
    except (_httpx.RequestError, _asyncio.TimeoutError, TimeoutError, OSError) as e:
        raise _routes_base.HTTPException(status_code=502, detail=f"TMDB 不可达: {type(e).__name__}") from e
    if resp.status_code == 401:
        raise _routes_base.HTTPException(status_code=400, detail=_tmdb_rejected_key_detail(key))
    if resp.status_code != 200:
        raise _routes_base.HTTPException(status_code=502, detail=f"TMDB 接口异常: HTTP {resp.status_code}")
    try:
        body = resp.json()
    except ValueError as e:
        raise _routes_base.HTTPException(status_code=502, detail="TMDB 响应不是有效 JSON") from e
    if not isinstance(body, dict) or body.get("success") is not True:
        raise _routes_base.HTTPException(status_code=502, detail="TMDB 响应异常：没有确认 Key 有效")
    return {"ok": True, "message": "TMDB 已接受这个 v3 API Key"}


@router.get("/admin/api/config/test/cloud115", response_class=JSONResponse)
async def config_test_cloud115(user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    return await cloud115_uc.test_cookie()


@router.get("/admin/api/config/test/mediahelp", response_class=JSONResponse)
async def config_test_mediahelp(user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    return await mediahelp_uc.test()


@router.post("/admin/api/config/test/mediahelp", response_class=JSONResponse)
async def config_test_mediahelp_with_payload(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    try:
        parsed = await request.json()
    except ValueError as exc:
        raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象") from exc
    if not isinstance(parsed, dict):
        raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    return await mediahelp_uc.test(parsed)


@router.post("/admin/api/config/test/telegram", response_class=JSONResponse)
async def config_test_telegram(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """只读探活 Telegram Bot Token：调 getMe 验证 token 与连通性。

    POST body 可带 `{"token": "..."}`：用前端 form 里当前值（即"先验证再保存"工作流）。
    body 缺失或 token 为空时回退到 settings.TG_BOT_TOKEN，保留旧 GET 行为兼容。

    不发送任何消息；仅作为 admin_config 页"测试连接"按钮的语义。
    """
    body: dict[str, Any] = {}
    try:
        parsed = await request.json()
        if isinstance(parsed, dict):
            body = parsed
        else:
            raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    except ValueError:
        raw_body = await request.body()
        if raw_body != b"":
            raise _routes_base.HTTPException(status_code=400, detail="请求体必须是 JSON 对象") from None
        body = {}

    token = str(body.get("token") or "").strip()
    if not token:
        settings = get_settings()
        token = str(getattr(settings, "TG_BOT_TOKEN", "") or "").strip()
    if not token:
        raise _routes_base.HTTPException(status_code=400, detail="未配置 TG_BOT_TOKEN")

    from tg_bot.infra.telegram_api import tg_call_json

    payload = await tg_call_json(
        "getMe",
        token=token,
        json_payload={},
        timeout=10.0,
        max_attempts=1,
        backoff=(0.0, 0.0),
        log_ctx="admin_config:test_telegram",
    )
    if not isinstance(payload, dict) or not payload.get("ok"):
        detail = "Telegram API 响应异常或 token 无效"
        if isinstance(payload, dict):
            description = str(payload.get("description") or payload.get("error") or "").strip()
            if description:
                detail = f"{detail}: {description}"
        raise _routes_base.HTTPException(status_code=502, detail=detail)
    bot = payload.get("result") or {}
    return {
        "ok": True,
        "username": bot.get("username") or "",
        "first_name": bot.get("first_name") or "",
        "id": bot.get("id"),
        "can_join_groups": bool(bot.get("can_join_groups")),
        "supports_inline_queries": bool(bot.get("supports_inline_queries")),
    }


@router.get("/admin/api/config/test/notifier", response_class=JSONResponse)
async def config_test_notifier(user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """只读探活 Notifier：用 NotifierFactory 干跑组装当前 NOTIFIER_TYPES，
    返回注册渠道列表与队列容量；不发送任何消息。"""
    from notifier.notifier_factory import _parse_notifier_types
    from notifier.notifiers.registry import default_registry, register_builtins

    register_builtins(default_registry)
    settings = get_settings()
    requested = _parse_notifier_types(settings)
    available = default_registry.list_registered()
    unknown = [t for t in requested if not default_registry.is_registered(t)]
    if unknown:
        raise _routes_base.HTTPException(
            status_code=400,
            detail=f"NOTIFIER_TYPES 包含未注册的渠道: {','.join(unknown)}; 可用: {','.join(available)}",
        )

    return {
        "ok": True,
        "configured_types": requested or ["telegram"],  # 空配置默认 telegram
        "available_types": available,
        "queue_capacity": int(getattr(settings, "NOTIFIER_MAX_QUEUE_SIZE", 0) or 0),
        "concurrency": int(getattr(settings, "NOTIFIER_WORKER_CONCURRENCY", getattr(settings, "NOTIFIER_CONCURRENCY", 0)) or 0),
        "dry_run": bool(getattr(settings, "NOTIFIER_DRY_RUN", False)),
        "parallel": bool(getattr(settings, "NOTIFIER_SEND_PARALLEL", False)),
    }


@router.get("/admin/api/config/test/webhook", response_class=JSONResponse)
async def config_test_webhook(user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """只读自检 Webhook：返回当前安全配置摘要。

    Webhook 是入站接口，"测试连通"无意义；这里给出可见性自检，让用户在 UI 上
    一眼看出 secret/IP 白名单是否已配置。
    """
    settings = get_settings()
    secret_set = bool(str(getattr(settings, "WEBHOOK_SECRET", "") or "").strip())
    allowed_ips = list(getattr(settings, "WEBHOOK_ALLOWED_IPS", []) or [])
    trust_proxy = bool(getattr(settings, "WEBHOOK_TRUST_PROXY_HEADERS", getattr(settings, "WEBHOOK_TRUST_PROXY", False)))

    issues: list[str] = []
    if not secret_set and not allowed_ips:
        issues.append("既无 Secret 也无 IP 白名单：任何来源都可调用 webhook")
    if proxy_hint := get_proxy_header_hint(settings):
        issues.append(proxy_header_hint_text(proxy_hint))
    return {
        "ok": True,
        "secret_set": secret_set,
        "allowed_ips_count": len(allowed_ips),
        "allowed_ips": allowed_ips,
        "trust_proxy": trust_proxy,
        "issues": issues,
    }
