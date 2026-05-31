"""WebSocket 握手鉴权。

复用与 HTTP 完全相同的 session 认证：Starlette SessionMiddleware 同时覆盖
http 与 websocket scope，故 ``websocket.session`` 与 ``request.session`` 同源。

与 ``admin.routes_base.get_admin_user`` 的差异：HTTP 版未登录抛 ``HTTPException(401)``；
WebSocket 在握手阶段不能用 HTTP 异常表达，需由调用方 ``await websocket.close(code=4401)``。
因此这里只做判定，返回登录用户名或 ``None``，关闭动作交给端点。
"""

from __future__ import annotations

from typing import Optional

from starlette.websockets import WebSocket

# 自定义关闭码（4000-4999 为应用私有区间）：未认证。
WS_CLOSE_UNAUTHORIZED = 4401


def get_admin_user_ws(websocket: WebSocket) -> Optional[str]:
    """从 websocket session 读取已登录管理员用户名；未登录返回 None。"""
    try:
        user = websocket.session.get("admin_logged_in")
    except (AssertionError, AttributeError):
        # session 不可用（SessionMiddleware 未覆盖此 scope）：视为未认证。
        return None
    if user:
        return str(user)
    return None


__all__ = ["get_admin_user_ws", "WS_CLOSE_UNAUTHORIZED"]
