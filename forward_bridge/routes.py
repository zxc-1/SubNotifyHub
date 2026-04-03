from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, Dict, Optional, Tuple
from urllib.parse import unquote

from fastapi import Depends, FastAPI, HTTPException, Request

import forward_bridge.routes_auth as auth_routes
import forward_bridge.routes_subscription as subscription_routes
from core.logging import get_biz_logger
from forward_bridge.jobs import ensure_sub_job, ensure_unsub_job
from forward_bridge.presenters import build_forward_response
from forward_bridge.routes_auth import auth_router
from forward_bridge.routes_subscription import subscription_router

from .config import (
    get_forward_bridge_debug,
    get_forward_bridge_enabled,
    get_mediahelp_base,
    log,
    verify_forward_token,
)
from .models import ForwardDataResponse, ForwardSubscribePayload
from .state import ForwardState
from .subscriptions_core import (
    get_subscriptions_snapshot,
    refresh_sub_cache,
)

biz = get_biz_logger(__name__)

_COMPAT_JOB_IMPORTS = (ensure_sub_job, ensure_unsub_job)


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
app.include_router(auth_router)
app.include_router(subscription_router)


def _pending_key(tmdb_id: int, season: Optional[int]) -> Tuple[int, Optional[int]]:
    return _STATE.key(int(tmdb_id), season)


def _pending_active(tmdb_id: int, season: Optional[int]) -> bool:
    return _STATE.pending_active(_pending_key(tmdb_id, season), kind="sub")


def _pending_unsub_active(tmdb_id: int, season: Optional[int]) -> bool:
    return _STATE.pending_active(_pending_key(tmdb_id, season), kind="unsub")


def ensure_enabled() -> None:
    """FastAPI dependency: reject requests when forward-bridge is disabled."""
    if not bool(get_forward_bridge_enabled()):
        raise HTTPException(status_code=503, detail="forward bridge disabled")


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


# 兼容导出：后台 jobs 已迁到 forward_bridge.jobs，主文件仅保留导入面。


@app.get("/ping", response_model=ForwardDataResponse)
async def ping() -> Dict[str, Any]:
    log("收到 /ping")
    # Keep as a liveness endpoint. Also expose readiness hints for troubleshooting.
    return build_forward_response(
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
                "tmdb_id": tmdb_id,
                "name": entry.get("name"),
                "uuid": entry.get("uuid"),
                "cron": entry.get("cron"),
                "selected_seasons": entry.get("selected_seasons") or [],
            }
        )
    return build_forward_response(True, "ok", data={"items": items})


# -------------------- API -------------------- #


# 兼容导出：真正实现已迁到 routes_auth，主文件只保留薄委托供旧调用方与旧测试继续 monkeypatch。
handle_login_access_token = auth_routes.handle_login_access_token


def login_access_token(request: Request):
    return handle_login_access_token(request)


handle_forward_user_subscribe_list = subscription_routes.handle_forward_user_subscribe_list
handle_forward_subscribe = subscription_routes.handle_forward_subscribe
handle_forward_unsubscribe = subscription_routes.handle_forward_unsubscribe
handle_forward_unsubscribe_by_mediaid = subscription_routes.handle_forward_unsubscribe_by_mediaid
handle_forward_subscribe_status = subscription_routes.handle_forward_subscribe_status


def forward_user_subscribe_list(username: str, refresh: bool = False):
    return handle_forward_user_subscribe_list(username, refresh=refresh)


def forward_subscribe(payload: ForwardSubscribePayload):
    return handle_forward_subscribe(payload)


def forward_unsubscribe(payload: ForwardSubscribePayload):
    return handle_forward_unsubscribe(payload)


def forward_unsubscribe_by_mediaid(
    mediaid: str,
    season: Optional[int] = None,
):
    return handle_forward_unsubscribe_by_mediaid(mediaid, season=season)


def forward_subscribe_status(
    mediaid: str,
    season: Optional[int] = None,
    refresh: bool = False,
):
    return handle_forward_subscribe_status(mediaid, season=season, refresh=refresh)
