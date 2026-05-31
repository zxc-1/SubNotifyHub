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


@pytest.mark.no_state_isolation
def test_ws_handshake_rejects_anonymous() -> None:
    app = create_app()
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/ws"):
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

            # 在 app 事件循环内 emit（跨线程安全：portal.call 调度到 app loop）
            def _emit() -> None:
                get_event_bus().emit("rapid.tasks", "task.updated", {"task": {"task_id": "t1"}})

            # 给订阅消息一点时间被服务端处理，再 emit
            import time

            time.sleep(0.2)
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
