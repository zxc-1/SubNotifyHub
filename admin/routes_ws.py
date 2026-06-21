"""WebSocket 实时推送端点（``/ws``）。

挂在 admin router 下，确保被 SessionMiddleware 覆盖（与 HTTP 后台同源 session 认证）。

流程：
1. 握手：读 ``websocket.session`` 判定登录，未登录 ``close(4401)`` 并直接返回。
2. ``WEBSOCKET_ENABLED=false`` 时拒绝（``close(4404)``），前端据此降级到轮询。
3. accept 后登记连接，进入接收循环处理控制消息：
   - ``subscribe`` / ``unsubscribe``：维护频道订阅（仅允许白名单频道）
   - ``pong`` / 任意消息：刷新心跳活跃时间
4. 断开（``WebSocketDisconnect`` 或异常）时从连接管理器注销，释放订阅。

广播不在此处发生——业务层 ``emit`` 入队，由 ``WebSocketDispatchService`` 后台分发。
"""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger_adapter
from core.websocket.auth import WS_CLOSE_UNAUTHORIZED, get_admin_user_ws
from core.websocket.channels import is_subscribable_channel
from core.websocket.manager import get_connection_manager
from core.websocket.models import WSControlMessage

logger = get_biz_logger_adapter(__name__)

router = APIRouter()

# 自定义关闭码（4000-4999 应用私有区间）。
_WS_CLOSE_DISABLED = 4404
_WS_CLOSE_BAD_MESSAGE = 4400


def _websocket_enabled() -> bool:
    """读取实时推送总开关；读取失败按禁用处理，避免配置异常时误开放。"""
    try:
        from settings.runtime import get_settings

        return parse_bool_flag(getattr(get_settings(), "WEBSOCKET_ENABLED", True), default=True)
    except Exception:
        logger.warn_once(
            "⚠️ 读取 WEBSOCKET_ENABLED 配置失败，按禁用处理。建议：检查 settings 装配；必要时设置 BIZ_DETAIL=1 查看细节。",
            key="websocket.endpoint.read_enabled_failed",
            exc_info=True,
        )
        return False


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    user = get_admin_user_ws(websocket)
    if not user:
        await websocket.close(code=WS_CLOSE_UNAUTHORIZED, reason="未登录")
        return

    if not _websocket_enabled():
        await websocket.close(code=_WS_CLOSE_DISABLED, reason="WebSocket 已禁用")
        return

    await websocket.accept()
    manager = get_connection_manager()
    conn_id = manager.register(websocket, user=user)
    try:
        await _serve(websocket, manager, conn_id)
    except WebSocketDisconnect:
        # 正常断开（客户端关闭/刷新）：无需告警。
        pass
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：WebSocket 连接处理异常（已清理连接）。建议：查看 traceback 确认客户端行为；必要时设置 BIZ_DETAIL=1 输出更多调试细节。",
            key="websocket.endpoint.serve_failed",
            exc_info=True,
        )
    finally:
        manager.unregister(conn_id)


async def _serve(websocket: WebSocket, manager, conn_id: str) -> None:
    """接收并处理客户端控制消息，直至断开。"""
    while True:
        raw = await websocket.receive_json()
        # 任意入站消息都刷新心跳活跃时间。
        manager.touch(conn_id)
        try:
            msg = WSControlMessage.model_validate(raw)
        except Exception:
            # 非法控制消息：忽略本条，不断开连接（容忍前端协议小瑕疵）。
            logger.detail("WebSocket 收到非法控制消息，已忽略 - conn_id=%s", conn_id)
            continue
        await _handle_control(websocket, manager, conn_id, msg)


async def _handle_control(websocket: WebSocket, manager, conn_id: str, msg: WSControlMessage) -> None:
    if msg.type == "pong":
        # 心跳已在 touch 中刷新，无需额外处理。
        return
    channel = (msg.channel or "").strip()
    if not channel:
        return
    if msg.type == "subscribe":
        if is_subscribable_channel(channel):
            manager.subscribe(conn_id, channel)
        else:
            logger.detail("WebSocket 拒绝订阅未知频道 - conn_id=%s, 频道=%s", conn_id, channel)
            # 发送错误响应给客户端
            await websocket.send_json({"type": "error", "error": f"频道 '{channel}' 不在白名单内", "channel": channel})
    elif msg.type == "unsubscribe":
        manager.unsubscribe(conn_id, channel)


__all__ = ["router"]
