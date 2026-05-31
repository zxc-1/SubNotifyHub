"""WebSocket 连接管理器。

职责：
- 注册/注销连接，分配 conn_id
- 维护频道订阅表（一个连接可订阅多个频道，一个频道可被多连接订阅）
- 按频道广播事件（并发推送，单连接失败自动清理，不影响其他连接）
- 记录心跳时间戳，供分发服务判定超时断开

并发约定：所有可变状态在单一事件循环内访问（FastAPI/uvicorn 单 loop），
故不加锁；broadcast 用 gather(return_exceptions=True) 容忍单连接异常。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from itertools import count
from typing import Any

from starlette.websockets import WebSocket

from core.logging import get_biz_logger_adapter

logger = get_biz_logger_adapter(__name__)

_conn_seq = count(1)


@dataclass
class _Connection:
    conn_id: str
    ws: WebSocket
    user: str
    subscriptions: set[str] = field(default_factory=set)
    last_seen: float = field(default_factory=time.time)


class ConnectionManager:
    """管理所有活动 WebSocket 连接及其频道订阅。"""

    def __init__(self) -> None:
        self._conns: dict[str, _Connection] = {}
        self._channels: dict[str, set[str]] = {}

    # ---- 连接生命周期 ----

    def register(self, ws: WebSocket, *, user: str) -> str:
        """登记一个已 accept 的连接，返回 conn_id。"""
        conn_id = f"ws-{next(_conn_seq)}"
        self._conns[conn_id] = _Connection(conn_id=conn_id, ws=ws, user=user)
        return conn_id

    def unregister(self, conn_id: str) -> None:
        """注销连接并从所有频道订阅表中移除。"""
        conn = self._conns.pop(conn_id, None)
        if conn is None:
            return
        for channel in conn.subscriptions:
            subs = self._channels.get(channel)
            if subs is not None:
                subs.discard(conn_id)
                if not subs:
                    self._channels.pop(channel, None)

    # ---- 订阅管理 ----

    def subscribe(self, conn_id: str, channel: str) -> None:
        conn = self._conns.get(conn_id)
        if conn is None:
            return
        conn.subscriptions.add(channel)
        self._channels.setdefault(channel, set()).add(conn_id)

    def unsubscribe(self, conn_id: str, channel: str) -> None:
        conn = self._conns.get(conn_id)
        if conn is not None:
            conn.subscriptions.discard(channel)
        subs = self._channels.get(channel)
        if subs is not None:
            subs.discard(conn_id)
            if not subs:
                self._channels.pop(channel, None)

    # ---- 心跳 ----

    def touch(self, conn_id: str) -> None:
        """更新连接最近活跃时间（收到 pong / 任意消息时调用）。"""
        conn = self._conns.get(conn_id)
        if conn is not None:
            conn.last_seen = time.time()

    def stale_conn_ids(self, *, timeout_sec: float) -> list[str]:
        """返回超过 timeout_sec 未活跃的连接 id 列表。"""
        deadline = time.time() - timeout_sec
        return [cid for cid, c in self._conns.items() if c.last_seen < deadline]

    # ---- 广播 ----

    async def broadcast(self, channel: str, event: dict[str, Any]) -> int:
        """向订阅了 channel 的所有连接推送事件。返回成功发送的连接数。

        单连接发送失败会被收集并在之后清理，不影响其余连接。
        """
        conn_ids = list(self._channels.get(channel, ()))
        if not conn_ids:
            return 0

        sent = 0
        broken: list[str] = []
        for conn_id in conn_ids:
            conn = self._conns.get(conn_id)
            if conn is None:
                continue
            try:
                await conn.ws.send_json(event)
                sent += 1
            except Exception:
                # 发送失败通常意味着连接已断开，标记清理（不打断其他连接推送）。
                broken.append(conn_id)

        for conn_id in broken:
            self.unregister(conn_id)
        return sent

    async def ping_all(self) -> None:
        """向所有连接发送 ping 帧（心跳）。失败连接标记清理。"""
        broken: list[str] = []
        for conn_id, conn in list(self._conns.items()):
            try:
                await conn.ws.send_json({"type": "ping"})
            except Exception:
                broken.append(conn_id)
        for conn_id in broken:
            self.unregister(conn_id)

    async def close(self, conn_id: str, *, code: int = 1000, reason: str = "") -> None:
        """主动关闭一个连接并注销。"""
        conn = self._conns.get(conn_id)
        if conn is not None:
            try:
                await conn.ws.close(code=code, reason=reason)
            except Exception:
                logger.detail("WebSocket 关闭连接时忽略异常 - conn_id=%s", conn_id)
            self.unregister(conn_id)

    # ---- 观测 ----

    @property
    def connection_count(self) -> int:
        return len(self._conns)

    @property
    def channel_count(self) -> int:
        return len(self._channels)


# 模块级单例：/ws 端点与 WebSocketDispatchService 必须共享同一个连接表，
# 否则端点登记的连接对分发服务不可见（广播命中不到）。仿 event_bus 的单例做法。
_manager = ConnectionManager()


def get_connection_manager() -> ConnectionManager:
    """返回全局连接管理器单例。"""
    return _manager


__all__ = ["ConnectionManager", "get_connection_manager"]
