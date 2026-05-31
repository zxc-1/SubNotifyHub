"""115 二维码登录 WebSocket 实时推送。

在二维码状态变化时推送事件到前端，消除轮询。
"""

from __future__ import annotations

from core.logging.bizlog import biz
from core.websocket import emit
from core.websocket.channels import config_cloud115_qr_channel


def emit_qr_status(qid: str, status: str, data: dict | None = None) -> None:
    """推送二维码状态变化到 WebSocket 频道。

    Args:
        qid: 二维码会话 ID
        status: 状态（waiting/scanned/success/expired/failed）
        data: 附加数据（如 success 时的 cookie）
    """
    try:
        channel = config_cloud115_qr_channel(qid)
        event_type = f"qr.{status}"
        payload = data or {}
        emit(channel, event_type, payload)
        biz.detail("115 二维码状态已推送", qid=qid, status=status)
    except Exception as e:
        # 非阻塞：推送失败不影响业务主流程
        biz.warn_once(
            "⚠️ 115 二维码状态推送失败（已降级继续）",
            key="cloud115.qr_websocket.emit_failed",
            qid=qid,
            status=status,
            error=str(e),
        )


__all__ = ["emit_qr_status"]
