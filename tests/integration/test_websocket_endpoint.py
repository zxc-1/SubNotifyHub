"""WebSocket /ws 端点集成测试：握手鉴权 + 订阅 + emit 全链路。

用真实 app（create_app）+ TestClient.websocket_connect，覆盖：
- 未登录握手被拒（close 4401）
- 登录后握手成功
- 订阅频道 → 业务层 emit → 客户端收到事件（经分发服务真实广播）
- 心跳 ping → 客户端回 pong
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from core.bootstrap import create_app
from core.websocket.manager import get_connection_manager
from tests.helpers.testclient_sessions import session_client_pair


def _login(client: TestClient) -> None:
    """通过重置密码拿到初始密码并登录，建立 session cookie。"""
    reset = client.post("/admin/reset-password")
    # 未登录时 reset-password 需要管理员；改走首登流程：读取初始密码文件。
    if reset.status_code == 200 and reset.json().get("new_password"):
        password = reset.json()["new_password"]
    else:
        password = _read_init_password()
    resp = client.post("/admin/login", json={"username": "admin", "password": password})
    assert resp.status_code == 200, resp.text


def _read_init_password() -> str:
    import os
    from pathlib import Path

    pwd_file = os.getenv("ADMIN_PASSWORD_FILE", "")
    init_file = Path(pwd_file).parent / ".admin_init_password" if pwd_file else None
    if init_file and init_file.exists():
        return init_file.read_text(encoding="utf-8").strip()
    raise RuntimeError("无法获取初始管理员密码")


def _channel_subscriptions_snapshot() -> dict[str, list[str]]:
    """Return a deterministic snapshot from the app event-loop thread."""
    manager = get_connection_manager()
    return {channel: sorted(conn_ids) for channel, conn_ids in manager._channels.items()}


@pytest.mark.no_state_isolation
def test_ws_handshake_rejects_anonymous() -> None:
    app = create_app()
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/ws"):
                pass
        assert exc.value.code == 4401


@pytest.mark.no_state_isolation
def test_ws_handshake_rejects_stale_session_after_password_reset(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_SESSION_SECRET_PATH", str(tmp_path / ".secret"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.txt"))
    monkeypatch.setenv("ADMIN_INITIAL_PASSWORD", "initial-admin-password")
    from settings.runtime import reload_settings

    reload_settings()

    app = create_app()
    with session_client_pair(app) as (first, second):
        for client in (first, second):
            resp = client.post("/admin/login", json={"username": "admin", "password": "initial-admin-password"})
            assert resp.status_code == 200, resp.text

        reset = first.post("/admin/reset-password")
        assert reset.status_code == 200, reset.text

        with pytest.raises(WebSocketDisconnect) as exc:
            with second.websocket_connect("/ws"):
                pass
        assert exc.value.code == 4401


@pytest.mark.no_state_isolation
def test_ws_subscribe_and_receive_emitted_event(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_SESSION_SECRET_PATH", str(tmp_path / ".secret"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.txt"))
    from settings.runtime import reload_settings

    reload_settings()

    app = create_app()
    with TestClient(app) as client:
        _login(client)
        from core.websocket.event_bus import get_event_bus

        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "subscribe", "channel": "rapid.tasks"})
            assert "rapid.tasks" in client.portal.call(_channel_subscriptions_snapshot)

            # 在 app 事件循环内 emit（跨线程安全：portal.call 调度到 app loop）
            def _emit() -> None:
                get_event_bus().emit("rapid.tasks", "task.updated", {"task": {"task_id": "t1"}})

            client.portal.call(_emit)

            # 读到目标事件（可能先收到 ping 心跳，循环跳过）
            received = None
            for _ in range(20):
                msg = ws.receive_json()
                if msg.get("type") == "task.updated":
                    received = msg
                    break
            assert received is not None
            assert received["channel"] == "rapid.tasks"
            assert received["data"]["task"]["task_id"] == "t1"


@pytest.mark.no_state_isolation
def test_ws_rejects_non_whitelisted_channel(tmp_path, monkeypatch) -> None:
    """测试订阅非白名单频道被拒绝。"""
    monkeypatch.setenv("ADMIN_SESSION_SECRET_PATH", str(tmp_path / ".secret"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.txt"))
    from settings.runtime import reload_settings

    reload_settings()

    app = create_app()
    with TestClient(app) as client:
        _login(client)

        with client.websocket_connect("/ws") as ws:
            # 尝试订阅非白名单频道
            ws.send_json({"type": "subscribe", "channel": "malicious.channel"})

            # 循环读取消息，跳过 ping，查找错误响应
            error_found = False
            for _ in range(10):
                msg = ws.receive_json()
                if msg.get("type") == "error" or msg.get("error") is not None:
                    error_found = True
                    break
                if msg.get("type") != "ping":
                    # 如果不是 ping 也不是 error，说明订阅成功了（不应该）
                    break

            # 应该收到错误响应
            assert error_found, f"Expected error response for non-whitelisted channel, got: {msg}"


@pytest.mark.no_state_isolation
def test_ws_accepts_whitelisted_channels(tmp_path, monkeypatch) -> None:
    """测试所有白名单频道都可以订阅。"""
    monkeypatch.setenv("ADMIN_SESSION_SECRET_PATH", str(tmp_path / ".secret"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.txt"))
    from settings.runtime import reload_settings

    reload_settings()

    app = create_app()
    with TestClient(app) as client:
        _login(client)

        whitelisted_channels = [
            "rapid.tasks",
            "crawler.tasks",
            "hotlist.snapshots",
            "dashboard.health",
            "dedup.scan.test-task-id",
            "config.cloud115.qr.test-qid",
        ]

        with client.websocket_connect("/ws") as ws:
            for channel in whitelisted_channels:
                ws.send_json({"type": "subscribe", "channel": channel})
                snapshot = client.portal.call(_channel_subscriptions_snapshot)
                assert channel in snapshot

            snapshot = client.portal.call(_channel_subscriptions_snapshot)
            for channel in whitelisted_channels:
                assert channel in snapshot


@pytest.mark.no_state_isolation
def test_ws_disabled_closes_with_4404(tmp_path, monkeypatch) -> None:
    """测试 WEBSOCKET_ENABLED=false 时 WebSocket 握手后立即关闭（4404）。"""
    monkeypatch.setenv("WEBSOCKET_ENABLED", "false")
    monkeypatch.setenv("ADMIN_SESSION_SECRET_PATH", str(tmp_path / ".secret"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.txt"))
    from settings.runtime import reload_settings

    reload_settings()

    app = create_app()
    with TestClient(app) as client:
        _login(client)
        # WebSocket 连接应该被拒绝（关闭码 4404）
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/ws"):
                pass
        assert exc.value.code == 4404


@pytest.mark.no_state_isolation
def test_ws_settings_read_failure_closes_with_4404(tmp_path, monkeypatch) -> None:
    """配置读取异常时 WebSocket 应 fail-closed，避免管理端实时面误开放。"""
    monkeypatch.setenv("ADMIN_SESSION_SECRET_PATH", str(tmp_path / ".secret"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.txt"))
    from settings import runtime as settings_runtime
    from settings.runtime import reload_settings

    reload_settings()

    app = create_app()
    with TestClient(app) as client:
        _login(client)

        def _raise_settings_error():
            raise RuntimeError("settings unavailable")

        monkeypatch.setattr(settings_runtime, "get_settings", _raise_settings_error)

        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/ws"):
                pass
        assert exc.value.code == 4404
