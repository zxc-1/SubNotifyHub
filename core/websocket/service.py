"""WebSocket 分发服务（实现 Service 协议）。

职责（范本：``core/services/poster_cache_evict.py``）：
- ``start()``：绑定事件总线队列，起两个后台 loop——
  ① 分发 worker：``await queue.get()`` → ``manager.broadcast(channel, event)``
  ② 心跳：每 ``ping_interval_s`` 秒 ``ping_all``，并断开 ``stale_timeout_s`` 内无活跃的连接
- ``stop()``：置 stop 事件 + 解绑队列 + 优雅等待两个 loop 退出（超时则 cancel）

设计约束：
- 与业务路径解耦：业务层只 ``emit`` 入队，广播在本服务后台完成。
- 单 loop 假设：ConnectionManager 不加锁，所有访问都在本事件循环内。
- ``CancelledError`` 必须重新抛出，保证 TaskRegistry 能干净取消。
"""

from __future__ import annotations

import asyncio
from typing import Any, Optional

from core.env_utils import env_float
from core.logging import get_biz_logger_adapter
from core.task_registry import TaskRegistry

from .event_bus import EventBus, get_event_bus
from .manager import ConnectionManager, get_connection_manager

logger = get_biz_logger_adapter(__name__)

# 心跳间隔 / 失活超时默认值（秒）。心跳间隔应明显小于失活超时，避免误杀活跃连接。
_DEFAULT_PING_INTERVAL_S = 30.0
_DEFAULT_STALE_TIMEOUT_S = 60.0


class WebSocketDispatchService:
    """消费事件总线队列并广播；同时维护连接心跳。"""

    name = "websocket_dispatch"

    def __init__(
        self,
        *,
        registry: TaskRegistry,
        manager: Optional[ConnectionManager] = None,
        event_bus: Optional[EventBus] = None,
    ) -> None:
        self._reg = registry
        self._manager = manager or get_connection_manager()
        self._bus = event_bus or get_event_bus()

        try:
            self._ping_interval_s = env_float("WEBSOCKET_PING_INTERVAL_SEC", _DEFAULT_PING_INTERVAL_S, min_value=1.0)
            self._stale_timeout_s = env_float("WEBSOCKET_STALE_TIMEOUT_SEC", _DEFAULT_STALE_TIMEOUT_S, min_value=2.0)
        except (ValueError, TypeError) as e:
            logger.detail(f"WebSocket 心跳配置读取失败，使用默认值 - 原因={type(e).__name__}")
            self._ping_interval_s = _DEFAULT_PING_INTERVAL_S
            self._stale_timeout_s = _DEFAULT_STALE_TIMEOUT_S

        self._stop_evt: asyncio.Event | None = None
        self._dispatch_task: asyncio.Task | None = None
        self._heartbeat_task: asyncio.Task | None = None

    @property
    def manager(self) -> ConnectionManager:
        return self._manager

    async def start(self) -> None:
        # 在事件循环内绑定队列（asyncio.Queue 必须绑定当前 loop）。
        queue = self._bus.bind_queue()

        stop_evt = asyncio.Event()
        self._stop_evt = stop_evt

        self._dispatch_task = await self._reg.create_task(self._dispatch_loop(queue, stop_evt), name=f"{self.name}_dispatch")
        self._heartbeat_task = await self._reg.create_task(self._heartbeat_loop(stop_evt), name=f"{self.name}_heartbeat")

    async def _dispatch_loop(self, queue: "asyncio.Queue[dict[str, Any]]", stop_evt: asyncio.Event) -> None:
        try:
            while not stop_evt.is_set():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    # 周期性醒来检查 stop_evt，避免停服时永久阻塞在 queue.get()。
                    continue
                channel = event.get("channel", "")
                try:
                    await self._manager.broadcast(channel, event)
                except Exception:
                    logger.warn_once(
                        "⚠️ 非关键异常已忽略：WebSocket 事件广播失败（已抑制，不影响业务主流程）。"
                        "建议：查看 traceback 确认连接状态；必要时设置 BIZ_DETAIL=1 输出更多调试细节。",
                        key="websocket.dispatch.broadcast_failed",
                        exc_info=True,
                    )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warn_once(
                "WebSocket 分发 worker：操作异常：crashed。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                exc=e,
            )

    async def _heartbeat_loop(self, stop_evt: asyncio.Event) -> None:
        try:
            while not stop_evt.is_set():
                try:
                    await asyncio.wait_for(stop_evt.wait(), timeout=max(1.0, float(self._ping_interval_s)))
                    break
                except asyncio.TimeoutError:
                    pass
                try:
                    await self._disconnect_stale()
                    await self._manager.ping_all()
                except Exception:
                    logger.warn_once(
                        "⚠️ 非关键异常已忽略：WebSocket 心跳循环异常（已抑制）。建议：查看 traceback 确认连接状态；必要时设置 BIZ_DETAIL=1 输出更多调试细节。",
                        key="websocket.heartbeat.failed",
                        exc_info=True,
                    )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warn_once(
                "WebSocket 心跳 worker：操作异常：crashed。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                exc=e,
            )

    async def _disconnect_stale(self) -> None:
        stale = self._manager.stale_conn_ids(timeout_sec=float(self._stale_timeout_s))
        for conn_id in stale:
            await self._manager.close(conn_id, code=4408, reason="心跳超时")

    async def stop(self) -> None:
        try:
            if self._stop_evt is not None:
                self._stop_evt.set()
        except (AttributeError, RuntimeError) as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：WebSocket 停止事件设置失败（已忽略） - 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )

        # 解绑队列：后续 emit 静默丢弃，避免停服后仍有事件积压。
        try:
            self._bus.unbind_queue()
        except Exception as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：WebSocket 事件总线解绑失败（已忽略） - 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )

        for t in (self._dispatch_task, self._heartbeat_task):
            await self._await_task_stop(t)

    async def _await_task_stop(self, t: asyncio.Task | None) -> None:
        if not t:
            return
        try:
            await asyncio.wait_for(t, timeout=10.0)
        except asyncio.TimeoutError:
            try:
                t.cancel()
            except (RuntimeError, AttributeError) as e:
                logger.warn_once(
                    f"⚠️ 非关键异常已忽略：WebSocket 任务取消失败（已忽略） - 原因={type(e).__name__}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                )
        except (asyncio.CancelledError, RuntimeError) as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：WebSocket 任务等待失败（已忽略） - 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )


__all__ = ["WebSocketDispatchService"]
