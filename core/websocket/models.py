"""WebSocket 消息模型。

定义服务端 → 客户端事件帧（WSEvent）与客户端 → 服务端控制消息（WSClientMessage）。
两者都走 JSON 传输，字段保持精简以降低带宽与解析成本。
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class WSEvent(BaseModel):
    """服务端推送给客户端的事件帧。

    - channel: 频道名（含参数化形式，如 ``dedup.scan.<task_id>``）
    - type: 事件类型（如 ``task.updated`` / ``scan.complete``）
    - data: 事件载荷（已是 jsonable 的 dict）
    - ts: 服务端事件时间戳（epoch 秒），便于客户端排序/调试
    """

    channel: str
    type: str
    data: dict[str, Any] = Field(default_factory=dict)
    ts: float = 0.0


class WSControlMessage(BaseModel):
    """客户端发给服务端的控制消息。

    - subscribe / unsubscribe: 订阅或退订某频道
    - pong: 心跳响应（回应服务端 ping）
    """

    type: Literal["subscribe", "unsubscribe", "pong"]
    channel: Optional[str] = None


__all__ = ["WSEvent", "WSControlMessage"]
