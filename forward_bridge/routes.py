from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Any, Dict, Optional
from urllib.parse import unquote

from fastapi import Depends, FastAPI, HTTPException

from core.logging import get_biz_logger
from core.task_registry import create_task_logged
from forward_bridge.jobs import ensure_sub_job, ensure_unsub_job
from forward_bridge.presenters import build_forward_response
from forward_bridge.routes_auth import auth_router
from forward_bridge.routes_auth import handle_login_access_token as auth_handle_login_access_token
from forward_bridge.routes_auth import login_access_token as auth_login_access_token
from forward_bridge.routes_subscription import forward_subscribe as subscription_forward_subscribe
from forward_bridge.routes_subscription import forward_subscribe_status as subscription_forward_subscribe_status
from forward_bridge.routes_subscription import forward_unsubscribe as subscription_forward_unsubscribe
from forward_bridge.routes_subscription import forward_unsubscribe_by_mediaid as subscription_forward_unsubscribe_by_mediaid
from forward_bridge.routes_subscription import forward_user_subscribe_list as subscription_forward_user_subscribe_list
from forward_bridge.routes_subscription import handle_forward_subscribe as subscription_handle_forward_subscribe
from forward_bridge.routes_subscription import handle_forward_subscribe_status as subscription_handle_forward_subscribe_status
from forward_bridge.routes_subscription import handle_forward_unsubscribe as subscription_handle_forward_unsubscribe
from forward_bridge.routes_subscription import handle_forward_unsubscribe_by_mediaid as subscription_handle_forward_unsubscribe_by_mediaid
from forward_bridge.routes_subscription import handle_forward_user_subscribe_list as subscription_handle_forward_user_subscribe_list
from forward_bridge.routes_subscription import subscription_router

from .config import (
    get_forward_bridge_debug,
    get_forward_bridge_enabled,
    get_mediahelp_base,
    log,
    verify_forward_token,
)
from .http_client import persist_mediahelp_token_to_env, request_mediahelp_login, save_mediahelp_login
from .models import ForwardDataResponse
from .notifications import notify_mediahelp
from .route_dependencies import ensure_enabled
from .state import ForwardState
from .subscription_api import ensure_mediahelp_subscription_from_payload
from .subscriptions_core import (
    get_sub_entry,
    get_subscriptions_snapshot,
    is_season_subscribed_from_cache,
    mh_delete_subscription,
    refresh_sub_cache,
)
from .subscriptions_tasks import unsubscribe_with_season

biz = get_biz_logger(__name__)


# One shared state instance for the forward-bridge FastAPI app.
_STATE = ForwardState()


@asynccontextmanager
async def _lifespan(app: FastAPI):
    # Keep lifespan crash-free: forward_bridge can be disabled or MediaHelp misconfigured.
    try:
        await _STATE.start()
    except (RuntimeError, ValueError, OSError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：forward_state 启动失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            原因=type(e).__name__,
            错误=str(e),
        )
    try:
        yield
    finally:
        try:
            await _STATE.shutdown()
        except (RuntimeError, ValueError, OSError) as e:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：forward_state 关闭失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                原因=type(e).__name__,
                错误=str(e),
            )


app = FastAPI(lifespan=_lifespan)

_ROUTE_SHARED_EXPORTS = (
    asyncio,
    create_task_logged,
    build_forward_response,
    ensure_sub_job,
    ensure_unsub_job,
    ensure_mediahelp_subscription_from_payload,
    json,
    get_mediahelp_base,
    log,
    request_mediahelp_login,
    save_mediahelp_login,
    persist_mediahelp_token_to_env,
    notify_mediahelp,
    get_sub_entry,
    get_subscriptions_snapshot,
    is_season_subscribed_from_cache,
    mh_delete_subscription,
    refresh_sub_cache,
    unsubscribe_with_season,
)


def _pending_key(tmdb_id: int, season: Optional[int], media_type: str = ""):
    return _STATE.key(int(tmdb_id), season, media_type)


def _pending_active(tmdb_id: int, season: Optional[int]) -> bool:
    return _STATE.pending_active(_pending_key(tmdb_id, season), kind="sub")


def _pending_unsub_active(tmdb_id: int, season: Optional[int]) -> bool:
    return _STATE.pending_active(_pending_key(tmdb_id, season), kind="unsub")


_resp = build_forward_response
handle_login_access_token = auth_handle_login_access_token
login_access_token = auth_login_access_token
forward_user_subscribe_list = subscription_forward_user_subscribe_list
forward_subscribe = subscription_forward_subscribe
forward_unsubscribe = subscription_forward_unsubscribe
forward_unsubscribe_by_mediaid = subscription_forward_unsubscribe_by_mediaid
forward_subscribe_status = subscription_forward_subscribe_status
handle_forward_user_subscribe_list = subscription_handle_forward_user_subscribe_list
handle_forward_subscribe = subscription_handle_forward_subscribe
handle_forward_unsubscribe = subscription_handle_forward_unsubscribe
handle_forward_unsubscribe_by_mediaid = subscription_handle_forward_unsubscribe_by_mediaid
handle_forward_subscribe_status = subscription_handle_forward_subscribe_status

app.include_router(auth_router)
app.include_router(subscription_router)


def _parse_tmdb_from_mediaid(mediaid: str) -> Optional[int]:
    """Parse tmdb id from Forward mediaid.

    Forward may send values like:
    - "tmdb:123"
    - "TMDB:tv:123"
    - URL-encoded variants

    We accept case-insensitive prefix and extract the last integer segment.
    """
    raw = unquote(mediaid or "")
    try:
        import re

        nums = re.findall(r"(\d+)", raw)
        if not nums:
            return None
        return int(nums[-1])
    except (ValueError, TypeError, IndexError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：解析 mediaid 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            input=repr(mediaid),
            原因=type(e).__name__,
        )
        return None


@app.get("/ping", response_model=ForwardDataResponse)
async def ping() -> Dict[str, Any]:
    log("收到 /ping")
    # Keep as a liveness endpoint. Also expose readiness hints for troubleshooting.
    return _resp(
        True,
        "forward-mediahelp-bridge alive",
        data={
            "enabled": bool(get_forward_bridge_enabled()),
            "mediahelp_base_configured": bool(get_mediahelp_base()),
        },
    )


# -------------------- Debug -------------------- #


@app.get(
    "/debug/sub-cache",
    response_model=ForwardDataResponse,
    dependencies=[Depends(verify_forward_token), Depends(ensure_enabled)],
)
async def debug_sub_cache():
    # 注意：debug 路由永远存在，但是否可用由运行态配置决定（无需重启容器）。
    if not get_forward_bridge_debug():
        raise HTTPException(status_code=404, detail="debug api disabled")

    await refresh_sub_cache()
    items = []
    for tmdb_id, entry in get_subscriptions_snapshot().items():
        items.append(
            {
                "tmdb_id": entry.get("tmdb_id") or (tmdb_id[1] if isinstance(tmdb_id, tuple) else tmdb_id),
                "media_type": entry.get("media_type") or "",
                "name": entry.get("name"),
                "uuid": entry.get("uuid"),
                "cron": entry.get("cron"),
                "selected_seasons": entry.get("selected_seasons") or [],
            }
        )
    return _resp(True, "ok", data={"items": items})


# -------------------- API -------------------- #
