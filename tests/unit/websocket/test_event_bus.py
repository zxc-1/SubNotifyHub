"""EventBus 与频道定义单元测试。"""

from __future__ import annotations

import asyncio

import pytest

from core.websocket.channels import (
    RAPID_TASKS,
    dedup_scan_channel,
    is_dedup_scan_channel,
    is_subscribable_channel,
)
from core.websocket.event_bus import EventBus


def test_channels_subscribable_whitelist() -> None:
    assert is_subscribable_channel(RAPID_TASKS) is True
    assert is_subscribable_channel(dedup_scan_channel("abc")) is True
    # 裸前缀（无 task_id）不可订阅
    assert is_subscribable_channel("dedup.scan.") is False
    # 未知频道拒绝
    assert is_subscribable_channel("evil") is False
    assert is_subscribable_channel("") is False


def test_dedup_channel_helpers() -> None:
    ch = dedup_scan_channel("t-1")
    assert ch == "dedup.scan.t-1"
    assert is_dedup_scan_channel(ch) is True
    assert is_dedup_scan_channel(RAPID_TASKS) is False


def test_event_bus_emit_before_bind_is_silent() -> None:
    bus = EventBus()
    assert bus.is_active is False
    # 队列未就绪时 emit 静默丢弃，不抛异常
    bus.emit(RAPID_TASKS, "task.updated", {"x": 1})
    assert bus.dropped_count == 0


@pytest.mark.asyncio
async def test_event_bus_emit_after_bind_enqueues() -> None:
    bus = EventBus()
    queue = bus.bind_queue()
    assert bus.is_active is True
    bus.emit(RAPID_TASKS, "task.updated", {"task_id": "t1"})
    event = await asyncio.wait_for(queue.get(), timeout=1.0)
    assert event["channel"] == RAPID_TASKS
    assert event["type"] == "task.updated"
    assert event["data"] == {"task_id": "t1"}
    assert isinstance(event["ts"], float) and event["ts"] > 0


@pytest.mark.asyncio
async def test_event_bus_unbind_stops_delivery() -> None:
    bus = EventBus()
    bus.bind_queue()
    bus.unbind_queue()
    assert bus.is_active is False
    bus.emit(RAPID_TASKS, "task.updated", {"x": 1})  # 不应抛异常


@pytest.mark.asyncio
async def test_event_bus_full_queue_drops_and_counts() -> None:
    bus = EventBus(max_queue=2)
    bus.bind_queue()
    # 填满队列后继续 emit：被丢弃并计数，但不抛异常
    bus.emit(RAPID_TASKS, "e", {"i": 1})
    bus.emit(RAPID_TASKS, "e", {"i": 2})
    bus.emit(RAPID_TASKS, "e", {"i": 3})
    bus.emit(RAPID_TASKS, "e", {"i": 4})
    assert bus.dropped_count == 2
