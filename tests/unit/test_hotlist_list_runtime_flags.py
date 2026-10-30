"""热榜列表接口带上运行配置，页面按真实行为写文案（是否在轮询、会不会自动建订阅、多久检查一次）。

读法与 douban_hotlist/poller.py、poller_flow.py 一致：HOTLIST_ENABLED、HOTLIST_AUTO_CREATE_SUBS、HOTLIST_POLL_INTERVAL_SEC。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import douban_hotlist.builtins as hotlist_builtins
import douban_hotlist.store as hotlist_store
from admin.routes_base import get_admin_user
from admin.routes_hotlist import _hotlist_runtime_flags
from core.bootstrap import create_app
from settings import get_settings


def test_runtime_flags_follow_settings() -> None:
    flags = _hotlist_runtime_flags(SimpleNamespace(HOTLIST_ENABLED=False, HOTLIST_AUTO_CREATE_SUBS=False, HOTLIST_POLL_INTERVAL_SEC=900))

    assert flags == {"hotlist_enabled": False, "auto_create_enabled": False, "poll_interval_sec": 900}


def test_runtime_flags_default_like_poller_when_unset() -> None:
    assert _hotlist_runtime_flags(SimpleNamespace()) == {"hotlist_enabled": True, "auto_create_enabled": True, "poll_interval_sec": 3600}


def test_hotlist_list_payload_carries_runtime_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hotlist_store, "list_subscriptions", lambda *, chat_id=None: [])
    monkeypatch.setattr(hotlist_store, "count_ignores_bulk", lambda *, pairs: {})
    monkeypatch.setattr(hotlist_builtins, "get_builtin_lists", lambda: [])
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    with TestClient(app) as client:
        resp = client.get("/admin/api/hotlist/list")

    assert resp.status_code == 200, resp.text
    payload: dict[str, Any] = resp.json()
    data = payload["data"] if payload.get("success") is True else payload
    expected = _hotlist_runtime_flags(get_settings())
    assert {key: data.get(key) for key in expected} == expected
