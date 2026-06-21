"""WebSocketDispatchService 生命周期单元测试。"""

from __future__ import annotations

import asyncio

import pytest

from core.task_registry import TaskRegistry
from core.websocket.event_bus import EventBus
from core.websocket.manager import ConnectionManager
from core.websocket.service import WebSocketDispatchService


class _FakeWS:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.closed: tuple[int, str] | None = None

    async def send_json(self, data: dict) -> None:
        self.sent.append(data)

    async def close(self, *, code: int = 1000, reason: str = "") -> None:
        self.closed = (code, reason)


@pytest.mark.asyncio
async def test_start_dispatches_event_to_subscriber() -> None:
    reg = TaskRegistry()
    mgr = ConnectionManager()
    bus = EventBus()
    svc = WebSocketDispatchService(registry=reg, manager=mgr, event_bus=bus)

    ws = _FakeWS()
    await svc.start()
    try:
        cid = mgr.register(ws, user="admin")
        mgr.subscribe(cid, "rapid.tasks")
        bus.emit("rapid.tasks", "task.updated", {"task_id": "t1"})
        # 等待分发 worker 消费并广播
        for _ in range(50):
            if ws.sent:
                break
            await asyncio.sleep(0.02)
        assert len(ws.sent) == 1
        assert ws.sent[0]["channel"] == "rapid.tasks"
        assert ws.sent[0]["data"] == {"task_id": "t1"}
    finally:
        await svc.stop()
        await reg.shutdown(timeout=5.0)


@pytest.mark.asyncio
async def test_stop_is_clean_and_unbinds_bus() -> None:
    reg = TaskRegistry()
    bus = EventBus()
    svc = WebSocketDispatchService(registry=reg, manager=ConnectionManager(), event_bus=bus)
    await svc.start()
    assert bus.is_active is True
    await svc.stop()
    # 停止后总线解绑，emit 静默丢弃
    assert bus.is_active is False
    bus.emit("rapid.tasks", "x", {})  # 不抛异常
    await reg.shutdown(timeout=5.0)


@pytest.mark.asyncio
async def test_stop_without_start_is_noop() -> None:
    reg = TaskRegistry()
    svc = WebSocketDispatchService(registry=reg, manager=ConnectionManager(), event_bus=EventBus())
    # 未 start 直接 stop 不应抛异常
    await svc.stop()
    await reg.shutdown(timeout=5.0)


@pytest.mark.asyncio
async def test_default_manager_is_singleton() -> None:
    from core.websocket.manager import get_connection_manager

    reg = TaskRegistry()
    svc = WebSocketDispatchService(registry=reg)
    assert svc.manager is get_connection_manager()


@pytest.mark.asyncio
async def test_start_is_idempotent_and_does_not_rebind_event_bus_queue() -> None:
    reg = TaskRegistry()
    mgr = ConnectionManager()
    bus = EventBus()
    svc = WebSocketDispatchService(registry=reg, manager=mgr, event_bus=bus)

    ws = _FakeWS()
    await svc.start()
    await svc.start()
    try:
        cid = mgr.register(ws, user="admin")
        mgr.subscribe(cid, "rapid.tasks")
        bus.emit("rapid.tasks", "task.updated", {"task_id": "t2"})
        for _ in range(50):
            if ws.sent:
                break
            await asyncio.sleep(0.02)
        assert len(ws.sent) == 1
        assert ws.sent[0]["data"] == {"task_id": "t2"}
    finally:
        await svc.stop()
        await reg.shutdown(timeout=5.0)
