"""ConnectionManager 单元测试（用 fake WebSocket，不依赖真实网络）。"""

from __future__ import annotations

import time

import pytest

from core.websocket.manager import ConnectionManager


class _FakeWS:
    """最小 WebSocket 替身：记录已发送 json，可设置 send 失败模拟断连。"""

    def __init__(self, *, fail: bool = False) -> None:
        self.sent: list[dict] = []
        self.closed: tuple[int, str] | None = None
        self._fail = fail

    async def send_json(self, data: dict) -> None:
        if self._fail:
            raise RuntimeError("connection broken")
        self.sent.append(data)

    async def close(self, *, code: int = 1000, reason: str = "") -> None:
        self.closed = (code, reason)


def test_register_and_counts() -> None:
    mgr = ConnectionManager()
    ws = _FakeWS()
    cid = mgr.register(ws, user="admin")
    assert cid.startswith("ws-")
    assert mgr.connection_count == 1
    mgr.unregister(cid)
    assert mgr.connection_count == 0


def test_subscribe_unsubscribe_channel_lifecycle() -> None:
    mgr = ConnectionManager()
    cid = mgr.register(_FakeWS(), user="admin")
    mgr.subscribe(cid, "rapid.tasks")
    assert mgr.channel_count == 1
    mgr.unsubscribe(cid, "rapid.tasks")
    # 频道空了应被清理
    assert mgr.channel_count == 0


def test_unregister_clears_channel_subscriptions() -> None:
    mgr = ConnectionManager()
    cid = mgr.register(_FakeWS(), user="admin")
    mgr.subscribe(cid, "rapid.tasks")
    mgr.subscribe(cid, "dedup.scan.t1")
    assert mgr.channel_count == 2
    mgr.unregister(cid)
    assert mgr.channel_count == 0


@pytest.mark.asyncio
async def test_broadcast_only_reaches_subscribers() -> None:
    mgr = ConnectionManager()
    a, b = _FakeWS(), _FakeWS()
    ca = mgr.register(a, user="admin")
    mgr.register(b, user="admin")
    mgr.subscribe(ca, "rapid.tasks")
    # b 不订阅
    sent = await mgr.broadcast("rapid.tasks", {"type": "task.updated"})
    assert sent == 1
    assert len(a.sent) == 1
    assert len(b.sent) == 0


@pytest.mark.asyncio
async def test_broadcast_cleans_broken_connection() -> None:
    mgr = ConnectionManager()
    good = _FakeWS()
    bad = _FakeWS(fail=True)
    cg = mgr.register(good, user="admin")
    cb = mgr.register(bad, user="admin")
    mgr.subscribe(cg, "rapid.tasks")
    mgr.subscribe(cb, "rapid.tasks")
    sent = await mgr.broadcast("rapid.tasks", {"x": 1})
    # 仅 good 成功，bad 被清理
    assert sent == 1
    assert mgr.connection_count == 1
    assert len(good.sent) == 1


@pytest.mark.asyncio
async def test_broadcast_no_subscribers_returns_zero() -> None:
    mgr = ConnectionManager()
    sent = await mgr.broadcast("rapid.tasks", {"x": 1})
    assert sent == 0


def test_stale_conn_ids_by_timeout() -> None:
    mgr = ConnectionManager()
    cid = mgr.register(_FakeWS(), user="admin")
    # 人为把 last_seen 拨到过去
    mgr._conns[cid].last_seen = time.time() - 120
    stale = mgr.stale_conn_ids(timeout_sec=60)
    assert cid in stale
    # touch 后不再算 stale
    mgr.touch(cid)
    assert mgr.stale_conn_ids(timeout_sec=60) == []


@pytest.mark.asyncio
async def test_ping_all_cleans_broken() -> None:
    mgr = ConnectionManager()
    good = _FakeWS()
    bad = _FakeWS(fail=True)
    mgr.register(good, user="admin")
    mgr.register(bad, user="admin")
    await mgr.ping_all()
    assert mgr.connection_count == 1
    assert good.sent[-1] == {"type": "ping"}


@pytest.mark.asyncio
async def test_close_connection() -> None:
    mgr = ConnectionManager()
    ws = _FakeWS()
    cid = mgr.register(ws, user="admin")
    await mgr.close(cid, code=4408, reason="超时")
    assert ws.closed == (4408, "超时")
    assert mgr.connection_count == 0
