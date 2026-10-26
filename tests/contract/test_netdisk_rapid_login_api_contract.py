from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from admin.routes_base import get_admin_user
from admin.routes_netdisk_rapid import router
from services.netdisk_rapid.credentials import RapidCredentialStore
from services.netdisk_rapid.login.base import LoginChallenge, LoginPollResult
from services.netdisk_rapid.login.service import SourceLoginService
from services.netdisk_rapid.runtime_factory import _NativeCapabilities
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class _Adapter:
    provider_id = "aliyun"
    method = "qr"
    label = "阿里云盘 App 扫码"
    owned_fields = ("refresh_token", "access_token", "user_id", "drive_id")

    def __init__(self) -> None:
        self.next = LoginPollResult("pending")

    async def start(self, client):
        del client
        return LoginChallenge(qr_content="https://passport.example.invalid/qr?ck=secret-ck", state={"ck": "secret-ck"})

    async def poll(self, client, state):
        del client, state
        return self.next


def _app() -> tuple[FastAPI, _Adapter, RapidCredentialStore]:
    adapter = _Adapter()
    credentials = RapidCredentialStore(AsyncInMemoryNetdiskRapidStore())
    login = SourceLoginService(
        credentials,
        adapters=[adapter],
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "admin"
    app.state.netdisk_rapid = SimpleNamespace(credentials=credentials, login=login)
    return app, adapter, credentials


async def test_qr_login_session_lifecycle_is_write_only() -> None:
    app, adapter, credentials = _app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
        started = await client.post("/api/netdisk-rapid/login-sessions", json={"provider_id": "aliyun", "method": "qr"})
        assert started.status_code == 200
        data = started.json()["data"]
        assert data["status"] == "pending"
        assert data["qr_image"].startswith("data:image/svg+xml;base64,")
        assert "secret-ck" not in started.text
        session_id = data["session_id"]

        adapter.next = LoginPollResult("authorized", values={"refresh_token": "synthetic-refresh", "user_id": "u-1"})
        polled = await client.get(f"/api/netdisk-rapid/login-sessions/{session_id}")
        assert polled.status_code == 200
        assert polled.json()["data"]["status"] == "authorized"
        assert polled.json()["data"]["configured"] is True
        assert "synthetic-refresh" not in polled.text

        cancelled = await client.delete(f"/api/netdisk-rapid/login-sessions/{session_id}")
        assert cancelled.status_code == 200
        gone = await client.get(f"/api/netdisk-rapid/login-sessions/{session_id}")
        assert gone.status_code == 404
        assert gone.json()["error"]["code"] == "LOGIN_SESSION_NOT_FOUND"
    async with credentials.lease("aliyun") as material:
        assert material.values["refresh_token"] == "synthetic-refresh"


async def test_login_rejects_unsupported_method_and_malformed_body() -> None:
    app, _, _ = _app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
        unsupported = await client.post("/api/netdisk-rapid/login-sessions", json={"provider_id": "quark", "method": "qr"})
        assert unsupported.status_code == 400
        assert unsupported.json()["error"]["code"] == "LOGIN_METHOD_UNSUPPORTED"
        malformed = await client.post("/api/netdisk-rapid/login-sessions", json={"provider_id": "aliyun", "method": "sms", "x": 1})
        assert malformed.status_code == 422


async def test_capabilities_list_login_methods_per_source() -> None:
    _, _, credentials = _app()
    login = SourceLoginService(credentials, adapters=[_Adapter()])
    capabilities = await _NativeCapabilities(credentials, login).get_capabilities()
    providers = {item["provider_id"]: item for item in capabilities["providers"]}
    assert providers["aliyun"]["login_methods"] == [{"method": "qr", "label": "阿里云盘 App 扫码"}]
    assert providers["quark"]["login_methods"] == []
    assert all(set(item) == {"provider", "provider_id", "label", "configured", "fields", "login_methods"} for item in capabilities["providers"])
