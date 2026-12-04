"""新增 admin_config 测试连接接口的契约测试：
- /admin/api/config/test/notifier
- /admin/api/config/test/telegram
- /admin/api/config/test/webhook

只读探活，不发送任何消息。
"""

from __future__ import annotations

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from core.bootstrap import create_app

pytestmark = pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")


def _make_client(monkeypatch, **client_kwargs) -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    return TestClient(app, **client_kwargs)


# ---------------------------------------------------------------------------
# /test/notifier
# ---------------------------------------------------------------------------


def test_config_test_notifier_returns_summary_when_types_valid(monkeypatch):
    import admin.routes_config as rc

    real_settings = rc.get_settings()
    fake = type("S", (), {})()
    for k in dir(real_settings):
        if k.startswith("_"):
            continue
        try:
            setattr(fake, k, getattr(real_settings, k))
        except Exception:  # noqa: BLE001
            continue
    fake.NOTIFIER_WORKER_CONCURRENCY = 3
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    # 默认 NOTIFIER_TYPES 为空，build_base_notifier 兜底走 telegram
    with _make_client(monkeypatch) as c:
        r = c.get("/admin/api/config/test/notifier")
        assert r.status_code == 200, r.text
        env = r.json()
        assert env.get("success") is True, env
        data = env.get("data") or {}
        assert isinstance(data.get("configured_types"), list)
        assert "telegram" in data.get("available_types", [])
        assert "queue_capacity" in data
        assert data["concurrency"] == 3


def test_config_test_notifier_reports_notifier_worker_concurrency(monkeypatch):
    import admin.routes_config as rc

    fake = type("S", (), {})()
    fake.NOTIFIER_TYPES = ""
    fake.NOTIFIER_MAX_QUEUE_SIZE = 123
    fake.NOTIFIER_WORKER_CONCURRENCY = 7
    fake.NOTIFIER_DRY_RUN = False
    fake.NOTIFIER_SEND_PARALLEL = False
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    with _make_client(monkeypatch) as c:
        r = c.get("/admin/api/config/test/notifier")
        assert r.status_code == 200, r.text
        env = r.json()
        assert env.get("success") is True, env
        data = env.get("data") or {}
        assert data["concurrency"] == 7


def test_config_test_notifier_400_when_types_unknown(monkeypatch):
    import admin.routes_config as rc

    real_settings = rc.get_settings()
    fake = type("S", (), {})()
    for k in dir(real_settings):
        if k.startswith("_"):
            continue
        try:
            setattr(fake, k, getattr(real_settings, k))
        except Exception:  # noqa: BLE001 — 某些 Pydantic 字段不可写，这里只做尽力复制
            continue
    fake.NOTIFIER_TYPES = "totally-fake-channel"
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    with _make_client(monkeypatch) as c:
        r = c.get("/admin/api/config/test/notifier")
        assert r.status_code == 400, r.text
        env = r.json()
        assert env.get("success") is False
        msg = ((env.get("error") or {}).get("message") or "").lower()
        assert "totally-fake-channel" in msg


# ---------------------------------------------------------------------------
# /test/telegram
# ---------------------------------------------------------------------------


def test_config_test_telegram_400_when_token_missing(monkeypatch):
    import admin.routes_config as rc

    real_settings = rc.get_settings()
    fake = type("S", (), {})()
    for k in dir(real_settings):
        if k.startswith("_"):
            continue
        try:
            setattr(fake, k, getattr(real_settings, k))
        except Exception:  # noqa: BLE001
            continue
    fake.TG_BOT_TOKEN = ""
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/telegram", json={})
        assert r.status_code == 400, r.text
        env = r.json()
        assert env.get("success") is False
        assert "TG_BOT_TOKEN" in str((env.get("error") or {}).get("message") or "")


def test_config_test_telegram_success_when_get_me_ok(monkeypatch):
    import admin.routes_config as rc

    real_settings = rc.get_settings()
    fake = type("S", (), {})()
    for k in dir(real_settings):
        if k.startswith("_"):
            continue
        try:
            setattr(fake, k, getattr(real_settings, k))
        except Exception:  # noqa: BLE001
            continue
    fake.TG_BOT_TOKEN = "fake:token"
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    async def _fake_tg_call_json(method, **kwargs):
        assert method == "getMe"
        return {
            "ok": True,
            "result": {
                "id": 12345,
                "username": "myhubbot",
                "first_name": "Hub",
                "can_join_groups": True,
                "supports_inline_queries": False,
            },
        }

    import tg_bot.infra.telegram_api as tg_api

    monkeypatch.setattr(tg_api, "tg_call_json", _fake_tg_call_json)

    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/telegram", json={})
        assert r.status_code == 200, r.text
        env = r.json()
        assert env.get("success") is True, env
        data = env.get("data") or {}
        assert data["username"] == "myhubbot"
        assert data["id"] == 12345


def test_config_test_telegram_502_when_get_me_fails(monkeypatch):
    import admin.routes_config as rc

    real_settings = rc.get_settings()
    fake = type("S", (), {})()
    for k in dir(real_settings):
        if k.startswith("_"):
            continue
        try:
            setattr(fake, k, getattr(real_settings, k))
        except Exception:  # noqa: BLE001
            continue
    fake.TG_BOT_TOKEN = "fake:token"
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    async def _fake_tg_call_json(method, **kwargs):
        return {"ok": False, "description": "Unauthorized"}

    import tg_bot.infra.telegram_api as tg_api

    monkeypatch.setattr(tg_api, "tg_call_json", _fake_tg_call_json)

    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/telegram", json={})
        assert r.status_code == 502, r.text
        env = r.json()
        assert env.get("success") is False
        assert "Unauthorized" in str((env.get("error") or {}).get("message") or "")


def test_config_test_telegram_uses_body_token_when_provided(monkeypatch):
    """P0-D: POST 带 token 时优先使用 body 里的，不读 settings。"""
    import admin.routes_config as rc

    real_settings = rc.get_settings()
    fake = type("S", (), {})()
    for k in dir(real_settings):
        if k.startswith("_"):
            continue
        try:
            setattr(fake, k, getattr(real_settings, k))
        except Exception:  # noqa: BLE001
            continue
    fake.TG_BOT_TOKEN = ""  # settings 未配；走 body
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    captured: dict[str, str] = {}

    async def _fake_tg_call_json(method, **kwargs):
        captured["token"] = kwargs.get("token", "")
        return {"ok": True, "result": {"id": 1, "username": "u"}}

    import tg_bot.infra.telegram_api as tg_api

    monkeypatch.setattr(tg_api, "tg_call_json", _fake_tg_call_json)

    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/telegram", json={"token": "form-supplied"})
        assert r.status_code == 200, r.text
        assert captured.get("token") == "form-supplied"


def test_config_test_telegram_rejects_non_object_body_instead_of_falling_back_to_settings_token(monkeypatch):
    import admin.routes_config as rc

    fake = type("S", (), {})()
    fake.TG_BOT_TOKEN = "old:saved-token"
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    calls: list[str] = []

    async def _fake_tg_call_json(method, **kwargs):
        calls.append(str(kwargs.get("token", "")))
        return {"ok": True, "result": {"id": 1, "username": "oldbot"}}

    import tg_bot.infra.telegram_api as tg_api

    monkeypatch.setattr(tg_api, "tg_call_json", _fake_tg_call_json)

    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/telegram", json=["not", "an", "object"])
        assert r.status_code == 400, r.text
        env = r.json()
        assert env.get("success") is False
        assert calls == []


# ---------------------------------------------------------------------------
# /test/mediahelp
# ---------------------------------------------------------------------------


def test_config_test_mediahelp_post_passes_form_credentials_to_usecase(monkeypatch):
    import admin.routes_config as rc

    captured: dict[str, object] = {}

    async def _fake_mediahelp_test(payload=None):
        captured["payload"] = payload
        return {"ok": True}

    monkeypatch.setattr(rc.mediahelp_uc, "test", _fake_mediahelp_test)

    with _make_client(monkeypatch) as c:
        r = c.post(
            "/admin/api/config/test/mediahelp",
            json={
                "base": "https://mediahelp.example",
                "username": "alice",
                "password": "secret",
            },
        )

    assert r.status_code == 200, r.text
    assert r.json().get("success") is True
    assert captured["payload"] == {
        "base": "https://mediahelp.example",
        "username": "alice",
        "password": "secret",
    }


def test_config_test_mediahelp_failure_keeps_its_code_where_the_page_reads_it(monkeypatch):
    # 配置页 mediahelpTest.ts 从 error.details.payload.code 读 code、把 error.message 原样显示：
    # 走真实用例、真实路由和响应信封中间件，确认两边对得上。
    from services.mediahelp import usecases as mediahelp_usecases

    monkeypatch.setattr(mediahelp_usecases, "get_mediahelp_base", lambda: "")

    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/mediahelp", json={"base": "", "username": "", "password": ""})

    assert r.status_code == 200, r.text
    env = r.json()
    assert env["success"] is False
    assert env["error"]["details"]["payload"]["code"] == "MEDIAHELP_NOT_CONFIGURED"
    assert "MediaHelp 地址" in env["error"]["message"] and "建议：" in env["error"]["message"]


def test_config_test_telegram_rejects_json_null_body_instead_of_falling_back_to_settings_token(monkeypatch):
    import admin.routes_config as rc

    fake = type("S", (), {})()
    fake.TG_BOT_TOKEN = "old:saved-token"
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    calls: list[str] = []

    async def _fake_tg_call_json(method, **kwargs):
        calls.append(str(kwargs.get("token", "")))
        return {"ok": True, "result": {"id": 1, "username": "oldbot"}}

    import tg_bot.infra.telegram_api as tg_api

    monkeypatch.setattr(tg_api, "tg_call_json", _fake_tg_call_json)

    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/telegram", content="null", headers={"content-type": "application/json"})
        assert r.status_code == 400, r.text
        env = r.json()
        assert env.get("success") is False
        assert calls == []


def test_config_test_telegram_rejects_whitespace_json_body_instead_of_falling_back_to_settings_token(monkeypatch):
    import admin.routes_config as rc

    fake = type("S", (), {})()
    fake.TG_BOT_TOKEN = "old:saved-token"
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    calls: list[str] = []

    async def _fake_tg_call_json(method, **kwargs):
        calls.append(str(kwargs.get("token", "")))
        return {"ok": True, "result": {"id": 1, "username": "oldbot"}}

    import tg_bot.infra.telegram_api as tg_api

    monkeypatch.setattr(tg_api, "tg_call_json", _fake_tg_call_json)

    with _make_client(monkeypatch) as c:
        r = c.post(
            "/admin/api/config/test/telegram",
            content="   ",
            headers={"content-type": "application/json"},
        )
        assert r.status_code == 400, r.text
        env = r.json()
        assert env.get("success") is False
        assert calls == []


# ---------------------------------------------------------------------------
# /test/emby
# ---------------------------------------------------------------------------


def test_config_test_emby_uses_saved_api_key_when_body_key_empty(monkeypatch):
    import admin.routes_config as rc

    fake = type("S", (), {})()
    fake.EMBY_BASE_URL = "http://saved-emby:8096/"
    fake.EMBY_API_KEY = "saved-api-key"
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    calls: list[tuple[str, dict[str, str]]] = []

    class _Resp:
        def __init__(self, payload):
            self.status_code = 200
            self._payload = payload

        def json(self):
            return self._payload

    class _FakeClient:
        async def get(self, url, *, params, timeout):
            calls.append((url, dict(params)))
            if url.endswith("/Users"):
                return _Resp([{"Id": "u1", "Name": "Admin"}])
            return _Resp({"ServerName": "SavedEmby", "Version": "1.0", "Id": "server-1"})

    async def _fake_get_http_client():
        return _FakeClient()

    monkeypatch.setattr(rc, "get_http_client", _fake_get_http_client)

    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/emby", json={"url": "http://form-emby:8096", "key": ""})
        assert r.status_code == 200, r.text
        env = r.json()
        assert env.get("success") is True, env
        assert (env.get("data") or {}).get("server", {}).get("server_name") == "SavedEmby"

    assert calls == [
        ("http://form-emby:8096/Users", {"api_key": "saved-api-key"}),
        ("http://form-emby:8096/System/Info/Public", {"api_key": "saved-api-key"}),
    ]


# ---------------------------------------------------------------------------
# /test/webhook
# ---------------------------------------------------------------------------


def test_config_test_emby_502_on_network_error(monkeypatch):
    """P0-C: emby 测试遇到网络异常应 502 而非 500。"""
    import asyncio

    import httpx

    import admin.routes_config as rc

    class _FakeClient:
        async def get(self, *_args, **_kwargs):
            raise httpx.ConnectError("connect refused")

    async def _fake_get_http_client():
        return _FakeClient()

    monkeypatch.setattr(rc, "get_http_client", _fake_get_http_client)

    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/emby", json={"url": "http://emby.example", "key": "k"})
        assert r.status_code == 502, r.text
        env = r.json()
        assert env.get("success") is False
        msg = (env.get("error") or {}).get("message") or ""
        assert "Emby" in msg

    # asyncio TimeoutError 也归到 502
    class _SlowClient:
        async def get(self, *_args, **_kwargs):
            raise asyncio.TimeoutError()

    async def _slow_get_http_client():
        return _SlowClient()

    monkeypatch.setattr(rc, "get_http_client", _slow_get_http_client)
    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/emby", json={"url": "http://emby.example", "key": "k"})
        assert r.status_code == 502, r.text

    # httpx.ReadTimeout（真实 httpx 超时形态，是 RequestError 子类）也归到 502
    class _ReadTimeoutClient:
        async def get(self, *_args, **_kwargs):
            raise httpx.ReadTimeout("read timed out")

    async def _read_timeout_get_http_client():
        return _ReadTimeoutClient()

    monkeypatch.setattr(rc, "get_http_client", _read_timeout_get_http_client)
    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/emby", json={"url": "http://emby.example", "key": "k"})
        assert r.status_code == 502, r.text
        msg = (r.json().get("error") or {}).get("message") or ""
        assert "ReadTimeout" in msg or "Emby" in msg

    # builtin TimeoutError（3.11+ asyncio.TimeoutError 的实际身份）也归到 502
    class _BuiltinTimeoutClient:
        async def get(self, *_args, **_kwargs):
            raise TimeoutError("builtin timeout")

    async def _builtin_timeout_get_http_client():
        return _BuiltinTimeoutClient()

    monkeypatch.setattr(rc, "get_http_client", _builtin_timeout_get_http_client)
    with _make_client(monkeypatch) as c:
        r = c.post("/admin/api/config/test/emby", json={"url": "http://emby.example", "key": "k"})
        assert r.status_code == 502, r.text


def test_test_emby_connection_returns_502_when_response_body_is_not_json(monkeypatch):
    import admin.routes_config as rc

    class _NonJsonResponse:
        status_code = 200

        def json(self):
            raise ValueError("not json")

    class _FakeClient:
        async def get(self, *_args, **_kwargs):
            return _NonJsonResponse()

    async def _fake_get_http_client():
        return _FakeClient()

    monkeypatch.setattr(rc, "get_http_client", _fake_get_http_client)

    with _make_client(monkeypatch, raise_server_exceptions=False) as c:
        r = c.post("/admin/api/config/test/emby", json={"url": "http://emby.example", "key": "k"})

    assert r.status_code == 502, r.text
    env = r.json()
    assert env.get("success") is False
    assert "JSON" in str((env.get("error") or {}).get("message") or "")


def test_config_test_webhook_reports_unsecured_state(monkeypatch):
    import admin.routes_config as rc

    real_settings = rc.get_settings()
    fake = type("S", (), {})()
    for k in dir(real_settings):
        if k.startswith("_"):
            continue
        try:
            setattr(fake, k, getattr(real_settings, k))
        except Exception:  # noqa: BLE001
            continue
    fake.WEBHOOK_SECRET = ""
    fake.WEBHOOK_ALLOWED_IPS = []
    fake.WEBHOOK_TRUST_PROXY_HEADERS = False
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    with _make_client(monkeypatch) as c:
        r = c.get("/admin/api/config/test/webhook")
        assert r.status_code == 200, r.text
        env = r.json()
        assert env.get("success") is True
        data = env.get("data") or {}
        assert data["secret_set"] is False
        assert data["allowed_ips_count"] == 0
        assert any("Secret" in i or "IP" in i for i in data.get("issues") or [])


def test_config_test_webhook_reads_webhook_trust_proxy_headers(monkeypatch):
    import admin.routes_config as rc

    real_settings = rc.get_settings()
    fake = type("S", (), {})()
    for k in dir(real_settings):
        if k.startswith("_"):
            continue
        try:
            setattr(fake, k, getattr(real_settings, k))
        except Exception:  # noqa: BLE001
            continue
    fake.WEBHOOK_SECRET = "super-secret"
    fake.WEBHOOK_ALLOWED_IPS = ["10.0.0.1"]
    fake.WEBHOOK_TRUST_PROXY = False
    fake.WEBHOOK_TRUST_PROXY_HEADERS = True
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    with _make_client(monkeypatch) as c:
        r = c.get("/admin/api/config/test/webhook")
        assert r.status_code == 200, r.text
        data = r.json().get("data") or {}
        assert data["trust_proxy"] is True


def test_config_test_webhook_reports_secure_state(monkeypatch):
    import admin.routes_config as rc

    real_settings = rc.get_settings()
    fake = type("S", (), {})()
    for k in dir(real_settings):
        if k.startswith("_"):
            continue
        try:
            setattr(fake, k, getattr(real_settings, k))
        except Exception:  # noqa: BLE001
            continue
    fake.WEBHOOK_SECRET = "super-secret"
    fake.WEBHOOK_ALLOWED_IPS = ["10.0.0.1", "10.0.0.2"]
    fake.WEBHOOK_TRUST_PROXY_HEADERS = True
    monkeypatch.setattr(rc, "get_settings", lambda: fake)

    with _make_client(monkeypatch) as c:
        r = c.get("/admin/api/config/test/webhook")
        assert r.status_code == 200, r.text
        env = r.json()
        assert env.get("success") is True
        data = env.get("data") or {}
        assert data["secret_set"] is True
        assert data["allowed_ips_count"] == 2
        assert data["trust_proxy"] is True
        assert data["issues"] == []
