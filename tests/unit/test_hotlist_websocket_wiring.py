"""Hotlist WebSocket 接线单元测试。

测试 douban_hotlist/websocket_wiring.py 的回调注入和事件推送。
"""

from __future__ import annotations


def test_hotlist_wiring_injects_callback() -> None:
    """测试 wire_hotlist_realtime_push 成功注入回调。"""
    from douban_hotlist.websocket_wiring import wire_hotlist_realtime_push

    # 调用接线函数（应该不抛异常）
    wire_hotlist_realtime_push()

    # 验证回调已注入（通过检查 store_snapshot_ops 模块的全局变量）
    from douban_hotlist import store_snapshot_ops

    assert store_snapshot_ops._on_snapshot_change is not None


def test_hotlist_callback_emits_event(monkeypatch) -> None:
    """测试 Hotlist 回调正确推送 WebSocket 事件。"""
    monkeypatch.setenv("WEBSOCKET_ENABLED", "true")

    from douban_hotlist.websocket_wiring import wire_hotlist_realtime_push

    wire_hotlist_realtime_push()

    # 模拟事件总线
    emitted_events = []

    def mock_emit(channel: str, event_type: str, data: dict) -> None:
        emitted_events.append({"channel": channel, "event_type": event_type, "data": data})

    from core.websocket.event_bus import get_event_bus

    event_bus = get_event_bus()

    # 使用 monkeypatch 修改 is_active 属性
    monkeypatch.setattr(type(event_bus), "is_active", property(lambda self: True))

    original_emit = event_bus.emit
    event_bus.emit = mock_emit

    try:
        # 触发回调
        from douban_hotlist import store_snapshot_ops

        if store_snapshot_ops._on_snapshot_change:
            store_snapshot_ops._on_snapshot_change(
                {
                    "list_key": "movie_top250",
                    "status": "success",
                    "list_title": "豆瓣电影 Top 250",
                    "last_success_ts": 1234567890.0,
                    "last_items": [],
                    "last_hash": "abc123",
                }
            )

        # 验证事件已推送
        assert len(emitted_events) == 1
        assert emitted_events[0]["channel"] == "hotlist.snapshots"
        assert emitted_events[0]["event_type"] == "snapshot.updated"
        assert emitted_events[0]["data"]["snapshot"]["list_key"] == "movie_top250"
    finally:
        event_bus.emit = original_emit


def test_hotlist_wiring_disabled_when_websocket_off(monkeypatch) -> None:
    """测试 WEBSOCKET_ENABLED=false 时不注入回调。"""
    monkeypatch.setenv("WEBSOCKET_ENABLED", "false")

    # 清空现有回调
    from douban_hotlist import store_snapshot_ops
    from douban_hotlist.websocket_wiring import wire_hotlist_realtime_push

    store_snapshot_ops._on_snapshot_change = None

    # 调用接线函数
    wire_hotlist_realtime_push()

    # 验证回调未注入
    assert store_snapshot_ops._on_snapshot_change is None


def test_hotlist_callback_non_blocking_on_error(monkeypatch) -> None:
    """测试回调推送失败时不阻塞业务逻辑。"""
    monkeypatch.setenv("WEBSOCKET_ENABLED", "true")

    from douban_hotlist.websocket_wiring import wire_hotlist_realtime_push

    wire_hotlist_realtime_push()

    # 模拟 emit 抛异常
    def mock_emit_error(channel: str, event_type: str, data: dict) -> None:
        raise RuntimeError("WebSocket emit failed")

    from core.websocket.event_bus import get_event_bus

    event_bus = get_event_bus()

    # 使用 monkeypatch 修改 is_active 属性
    monkeypatch.setattr(type(event_bus), "is_active", property(lambda self: True))

    original_emit = event_bus.emit
    event_bus.emit = mock_emit_error

    try:
        # 触发回调（应该不抛异常）
        from douban_hotlist import store_snapshot_ops

        if store_snapshot_ops._on_snapshot_change:
            store_snapshot_ops._on_snapshot_change(
                {
                    "list_key": "movie_top250",
                    "status": "success",
                    "list_title": "豆瓣电影 Top 250",
                    "last_success_ts": 1234567890.0,
                    "last_items": [],
                    "last_hash": "abc123",
                }
            )
        # 如果到这里没有抛异常，说明非阻塞成功
    finally:
        event_bus.emit = original_emit
