"""WebSocket 握手鉴权。

复用与 HTTP 完全相同的 session 认证：Starlette SessionMiddleware 同时覆盖
http 与 websocket scope，故 ``websocket.session`` 与 ``request.session`` 同源。

与 ``admin.routes_base.get_admin_user`` 的差异：HTTP 版未登录抛 ``HTTPException(401)``；
WebSocket 在握手阶段不能用 HTTP 异常表达，需由调用方 ``await websocket.close(code=4401)``。
因此这里只做判定，返回登录用户名或 ``None``，关闭动作交给端点。
"""

from __future__ import annotations

import hmac
from typing import Optional

from starlette.websockets import WebSocket

from core.admin_auth import ADMIN_SESSION_VERSION_SESSION_KEY, admin_session_version_from_record, load_admin_record
from core.logging import get_biz_logger_adapter
from settings.runtime import get_settings

# 自定义关闭码（4000-4999 为应用私有区间）：未认证。
WS_CLOSE_UNAUTHORIZED = 4401
logger = get_biz_logger_adapter(__name__)


def get_admin_user_ws(websocket: WebSocket) -> Optional[str]:
    """从 websocket session 读取已登录管理员用户名；未登录返回 None。"""
    try:
        session = websocket.session
        user = session.get("admin_logged_in")
    except (AssertionError, AttributeError):
        # session 不可用（SessionMiddleware 未覆盖此 scope）：视为未认证。
        return None
    if not user:
        return None
    session_version = str(session.get(ADMIN_SESSION_VERSION_SESSION_KEY) or "").strip()
    rec = load_admin_record(settings=get_settings())
    rec_user = str((rec or {}).get("username") or "")
    rec_version = admin_session_version_from_record(rec)
    if session_version and rec_version and rec_user == str(user) and hmac.compare_digest(session_version, rec_version):
        return str(user)
    try:
        session.clear()
    except Exception as exc:
        logger.warn_once(
            "⚠️ WebSocket stale session 清理失败：已拒绝握手但旧 cookie 可能继续重试。建议检查 SessionMiddleware/session backend 状态。",
            key="websocket.auth.stale_session_clear_failed",
            reason=type(exc).__name__,
            exc_info=True,
        )
    return None


__all__ = ["get_admin_user_ws", "WS_CLOSE_UNAUTHORIZED"]
