"""WebSocket 事件总线（模块级单例）。

设计动机：事件 emit 点位于业务层最底层（如 ``task_store.update_task``），
那里拿不到 app / connection_manager 引用。因此用一个模块级单例 EventBus
（仿 ``core.metrics.metrics``），业务层只依赖顶层 ``emit()`` 便捷函数。

关键约束：
- ``emit()`` 必须**非阻塞**，绝不拖慢业务路径——用 ``put_nowait``，队列满即丢弃并告警。
- 分发由 ``WebSocketDispatchService`` 的后台 worker 消费队列后广播，与业务解耦。
- 队列尚未就绪（服务未启动 / 已关闭）时，事件静默丢弃（功能降级，不报错）。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Optional

from core.logging import get_biz_logger_adapter

logger = get_biz_logger_adapter(__name__)

# 队列上限：积压超过此值说明消费端严重滞后，丢弃新事件优于无限增长打爆内存。
_DEFAULT_MAX_QUEUE = 2000


class EventBus:
    """事件队列。业务层 emit → 队列 → 分发 worker 广播。"""

    def __init__(self, *, max_queue: int = _DEFAULT_MAX_QUEUE) -> None:
        self._max_queue = max(1, int(max_queue))
        self._queue: Optional[asyncio.Queue[dict[str, Any]]] = None
        self._dropped = 0

    def bind_queue(self) -> "asyncio.Queue[dict[str, Any]]":
        """由分发服务在启动时调用，创建/重建队列并返回。

        必须在事件循环内调用（asyncio.Queue 绑定当前 loop）。
        """
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=self._max_queue)
        self._queue = queue
        self._dropped = 0
        return queue

    def unbind_queue(self) -> None:
        """分发服务停止时调用，断开队列引用，后续 emit 静默丢弃。"""
        self._queue = None

    @property
    def is_active(self) -> bool:
        """队列是否就绪（分发服务已启动）。

        供 emit 点在构造 payload 前做廉价短路：未就绪时直接跳过昂贵的序列化。
        """
        return self._queue is not None

    def emit(self, channel: str, event_type: str, data: dict[str, Any]) -> None:
        """非阻塞投递一个事件。队列未就绪或已满则丢弃（仅告警，不抛异常）。"""
        queue = self._queue
        if queue is None:
            # 服务未启动（或非 API 角色）：实时推送不可用，静默降级。
            return
        event = {"channel": channel, "type": event_type, "data": data, "ts": time.time()}
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            self._dropped += 1
            logger.warn_once(
                "⚠️ WebSocket 事件队列已满：已丢弃本次实时事件（不影响业务主流程）。建议：检查是否有大量连接积压或分发 worker 滞后；必要时调大队列上限。",
                key="websocket.event_bus.queue_full",
                频道=channel,
                事件类型=event_type,
                累计丢弃=self._dropped,
            )

    @property
    def dropped_count(self) -> int:
        return self._dropped


# 模块级单例（仿 core.metrics.metrics）。
_event_bus = EventBus()


def get_event_bus() -> EventBus:
    """返回全局事件总线单例。"""
    return _event_bus


def emit(channel: str, event_type: str, data: dict[str, Any]) -> None:
    """顶层便捷函数：向全局事件总线投递事件（非阻塞）。

    业务层应优先用本函数，避免直接持有 EventBus 实例。
    """
    _event_bus.emit(channel, event_type, data)


__all__ = ["EventBus", "get_event_bus", "emit"]
