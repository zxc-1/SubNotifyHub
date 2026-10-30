from __future__ import annotations

import pytest

import services.mediahelp.usecases as mediahelp_usecases


@pytest.mark.asyncio
async def test_mediahelp_login_returns_original_error_when_post_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, object]] = []

    class _FakeClient:
        async def post(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            calls.append(("post", (args, kwargs)))
            raise RuntimeError("boom")

        async def aclose(self) -> None:
            calls.append(("aclose", None))

    monkeypatch.setattr(mediahelp_usecases, "get_mediahelp_base", lambda: "https://mediahelp.example")

    async def _get_http_client():
        return _FakeClient()

    async def _notify_mediahelp(*args, **kwargs):
        return None

    monkeypatch.setattr(mediahelp_usecases, "get_http_client", _get_http_client)
    monkeypatch.setattr(mediahelp_usecases, "notify_mediahelp", _notify_mediahelp)
    monkeypatch.setattr(mediahelp_usecases, "log_run", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases, "log_ok", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases, "get_trace_id", lambda: "trace-1")
    monkeypatch.setattr(mediahelp_usecases.logger, "warn", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases.logger, "warn_once", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases.logger, "fail", lambda *args, **kwargs: None)

    result = await mediahelp_usecases.login({"username": "alice", "password": "secret"})

    assert result == {"ok": False, "detail": "boom"}
    assert calls == [("post", (("https://mediahelp.example/api/v1/auth/login",), {"json": {"username": "alice", "password": "secret"}}))]


@pytest.mark.asyncio
async def test_mediahelp_login_preserves_http_error_when_failure_notification_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    class _FakeResponse:
        status_code = 401

        def json(self):  # type: ignore[no-untyped-def]
            raise AssertionError("non-200 login response should not parse json")

        async def aclose(self) -> None:
            calls.append("aclose")

    class _FakeClient:
        async def post(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            calls.append(("post", (args, kwargs)))
            return _FakeResponse()

    monkeypatch.setattr(mediahelp_usecases, "get_mediahelp_base", lambda: "https://mediahelp.example")

    async def _get_http_client():
        return _FakeClient()

    async def _notify_mediahelp(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls.append(("notify", args, kwargs))
        raise OSError("notify down")

    monkeypatch.setattr(mediahelp_usecases, "get_http_client", _get_http_client)
    monkeypatch.setattr(mediahelp_usecases, "notify_mediahelp", _notify_mediahelp)
    monkeypatch.setattr(mediahelp_usecases, "log_run", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases, "log_ok", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases, "get_trace_id", lambda: "trace-1")
    monkeypatch.setattr(mediahelp_usecases.logger, "warn", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases.logger, "warn_once", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases.logger, "fail", lambda *args, **kwargs: None)

    result = await mediahelp_usecases.login({"username": "alice", "password": "secret"})

    assert result == {"ok": False, "detail": "http_401", "code": "MEDIAHELP_LOGIN_FAILED"}
    assert "aclose" in calls


@pytest.mark.asyncio
async def test_mediahelp_login_uses_payload_base_and_saved_password_when_payload_password_is_masked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, object]] = []

    class _FakeSettings:
        MEDIAHELP_LOGIN_USERNAME = "saved-user"
        MEDIAHELP_LOGIN_PASSWORD = "saved-secret"

    class _FakeResponse:
        status_code = 200

        def json(self):  # type: ignore[no-untyped-def]
            return {"data": {"access_token": "token-from-mediahelp"}}

        async def aclose(self) -> None:
            calls.append(("aclose", None))

    class _FakeClient:
        async def post(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            calls.append(("post", (args, kwargs)))
            return _FakeResponse()

    async def _get_http_client():
        return _FakeClient()

    async def _notify_mediahelp(*args, **kwargs):
        return None

    monkeypatch.setattr(mediahelp_usecases, "get_mediahelp_base", lambda: "")
    monkeypatch.setattr(mediahelp_usecases, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(mediahelp_usecases, "get_http_client", _get_http_client)
    monkeypatch.setattr(mediahelp_usecases, "notify_mediahelp", _notify_mediahelp)
    monkeypatch.setattr(mediahelp_usecases, "set_mediahelp_token", lambda *args, **kwargs: True)
    monkeypatch.setattr(mediahelp_usecases, "reload_settings", lambda: None)
    monkeypatch.setattr(mediahelp_usecases, "log_run", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases, "log_ok", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases.logger, "warn", lambda *args, **kwargs: None)
    monkeypatch.setattr(mediahelp_usecases.logger, "warn_once", lambda *args, **kwargs: None)
    import core.storage as storage

    monkeypatch.setattr(storage, "update_env_file", lambda *args, **kwargs: True)

    result = await mediahelp_usecases.login(
        {
            "base": "https://form-mediahelp.example/",
            "username": "form-user",
            "password": "****",
        }
    )

    assert result == {"ok": True}
    assert calls[0] == (
        "post",
        (
            ("https://form-mediahelp.example/api/v1/auth/login",),
            {"json": {"username": "form-user", "password": "saved-secret"}},
        ),
    )


@pytest.mark.asyncio
async def test_mediahelp_test_refreshes_missing_token_from_saved_credentials_before_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, object]] = []

    class _FakeSettings:
        MEDIAHELP_TOKEN = ""
        MEDIAHELP_LOGIN_USERNAME = "saved-user"
        MEDIAHELP_LOGIN_PASSWORD = "saved-secret"

    async def _login(payload):
        calls.append(("login", payload))
        return {"ok": True}

    async def _mh_request_json(method, url, **kwargs):  # type: ignore[no-untyped-def]
        calls.append(("mh_request_json", (method, url, kwargs)))
        return 200, {"data": []}, None, ""

    monkeypatch.setattr(mediahelp_usecases, "get_mediahelp_base", lambda: "https://mediahelp.example")
    monkeypatch.setattr(mediahelp_usecases, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(mediahelp_usecases, "have_token", lambda: False)
    monkeypatch.setattr(mediahelp_usecases, "login", _login)
    monkeypatch.setattr(mediahelp_usecases, "mh_request_json", _mh_request_json)
    monkeypatch.setattr(mediahelp_usecases.logger, "warn", lambda *args, **kwargs: None)

    result = await mediahelp_usecases.test()

    assert result == {"ok": True}
    assert calls[0] == ("login", None)
    assert calls[1][0] == "mh_request_json"


@pytest.mark.asyncio
# 连不上（network_error）不发登录通知，见 test_admin_login_unreachable_is_not_reported_as_login_failed
@pytest.mark.parametrize("outcome", ["ok", "http_error", "missing_token"])
async def test_admin_login_notifications_use_generic_webui_source(monkeypatch, outcome):
    from unittest.mock import AsyncMock

    import httpx

    import core.storage as storage

    notifications = []
    response = httpx.Response(401 if outcome == "http_error" else 200, json={"data": {} if outcome == "missing_token" else {"access_token": "synthetic-token"}})
    post = AsyncMock(return_value=response)

    async def notify(event, payload):
        notifications.append((event, payload))

    from types import SimpleNamespace

    monkeypatch.setattr(mediahelp_usecases, "get_mediahelp_base", lambda: "http://audit.invalid")
    monkeypatch.setattr(mediahelp_usecases, "get_http_client", AsyncMock(return_value=SimpleNamespace(post=post)))
    monkeypatch.setattr(mediahelp_usecases, "notify_mediahelp", notify)
    # 返回 False/None 表示 token 没写进去（见 test_admin_login_token_store_failure_is_not_reported_as_success）
    monkeypatch.setattr(mediahelp_usecases, "set_mediahelp_token", lambda *args, **kwargs: True)
    monkeypatch.setattr(mediahelp_usecases, "reload_settings", lambda: None)
    monkeypatch.setattr(storage, "update_env_file", lambda *args, **kwargs: True)

    result = await mediahelp_usecases.login({"username": "audit-user", "password": "synthetic-password"})
    assert result["ok"] is (outcome == "ok")
    assert len(notifications) == 1
    event, data = notifications[0]
    assert event == ("mediahelp_login_success" if outcome == "ok" else "mediahelp_login_failed")
    assert data["source_tag"] == "Web UI"
    assert data["login_via"] == "webui"
    assert response.is_closed


def _patch_login_http(monkeypatch: pytest.MonkeyPatch, post) -> list:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    notifications: list = []

    async def notify(event, payload):
        notifications.append((event, payload))

    monkeypatch.setattr(mediahelp_usecases, "get_mediahelp_base", lambda: "http://audit.invalid")
    monkeypatch.setattr(mediahelp_usecases, "get_http_client", AsyncMock(return_value=SimpleNamespace(post=post)))
    monkeypatch.setattr(mediahelp_usecases, "notify_mediahelp", notify)
    return notifications


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["connect_error", "read_timeout", "http_502", "http_503"])
async def test_admin_login_unreachable_is_not_reported_as_login_failed(monkeypatch, failure):
    from unittest.mock import AsyncMock

    import httpx

    post = AsyncMock()
    if failure == "connect_error":
        post.side_effect = httpx.ConnectError("synthetic connect error")
    elif failure == "read_timeout":
        post.side_effect = httpx.ReadTimeout("synthetic read timeout")
    else:
        post.return_value = httpx.Response(int(failure.removeprefix("http_")), text="bad gateway")
    notifications = _patch_login_http(monkeypatch, post)

    result = await mediahelp_usecases.login({"username": "audit-user", "password": "synthetic-password"})

    assert result["ok"] is False
    assert result["code"] == "MEDIAHELP_UNREACHABLE"
    assert "连不上" in result["detail"] and "不算登录失败" in result["detail"]
    assert notifications == []


@pytest.mark.asyncio
async def test_admin_login_rejected_is_reported_as_login_failed(monkeypatch):
    from unittest.mock import AsyncMock

    import httpx

    notifications = _patch_login_http(monkeypatch, AsyncMock(return_value=httpx.Response(401, json={"detail": "Incorrect password"})))

    result = await mediahelp_usecases.login({"username": "audit-user", "password": "synthetic-password"})

    assert result == {"ok": False, "detail": "http_401", "code": "MEDIAHELP_LOGIN_FAILED"}
    assert [event for event, _ in notifications] == ["mediahelp_login_failed"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,text,code",
    [
        (429, "slow down", "MEDIAHELP_RATE_LIMITED"),
        (404, "Not Found", "MEDIAHELP_UNEXPECTED_RESPONSE"),
        (200, "<html>login page</html>", "MEDIAHELP_UNEXPECTED_RESPONSE"),
    ],
    ids=["http_429", "http_404", "http_200_not_json"],
)
async def test_admin_login_answers_that_are_not_a_rejection_are_not_reported_as_login_failed(monkeypatch, status, text, code):
    from unittest.mock import AsyncMock

    import httpx

    notifications = _patch_login_http(monkeypatch, AsyncMock(return_value=httpx.Response(status, text=text)))

    result = await mediahelp_usecases.login({"username": "audit-user", "password": "synthetic-password"})

    assert result["ok"] is False
    assert result["code"] == code
    assert "不算登录失败" in result["detail"]
    assert notifications == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "headers,wait",
    [({"Retry-After": "90"}, "等 2 分钟后再试"), ({"Retry-After": "45"}, "等 45 秒后再试"), ({}, "稍等几分钟再试")],
    ids=["90s", "45s", "missing"],
)
async def test_admin_login_rate_limit_tells_how_long_to_wait(monkeypatch, headers, wait):
    from unittest.mock import AsyncMock

    import httpx

    notifications = _patch_login_http(monkeypatch, AsyncMock(return_value=httpx.Response(429, text="slow down", headers=headers)))

    result = await mediahelp_usecases.login({"username": "audit-user", "password": "synthetic-password"})

    assert result["code"] == "MEDIAHELP_RATE_LIMITED"
    assert wait in result["detail"] and "不算登录失败" in result["detail"]
    assert notifications == []


@pytest.mark.asyncio
async def test_admin_login_unexpected_error_is_not_reported_as_login_failed(monkeypatch):
    from unittest.mock import AsyncMock

    notifications = _patch_login_http(monkeypatch, AsyncMock(side_effect=RuntimeError("boom")))

    result = await mediahelp_usecases.login({"username": "audit-user", "password": "synthetic-password"})

    assert result == {"ok": False, "detail": "boom"}
    assert notifications == []


def _patch_env_writes(monkeypatch: pytest.MonkeyPatch) -> list:
    import core.storage as storage

    writes: list = []
    monkeypatch.setattr(storage, "update_env_file", lambda updates, *args, **kwargs: writes.append(("env", updates)) or True)
    monkeypatch.setattr(mediahelp_usecases, "reload_settings", lambda: writes.append(("reload", None)))
    return writes


@pytest.mark.asyncio
@pytest.mark.parametrize("store", ["returns_false", "raises"])
async def test_admin_login_token_store_failure_is_not_reported_as_success(monkeypatch, store):
    from unittest.mock import AsyncMock

    import httpx

    def set_token(*_args, **_kwargs):
        if store == "raises":
            raise RuntimeError("synthetic state lock error")
        return False

    notifications = _patch_login_http(monkeypatch, AsyncMock(return_value=httpx.Response(200, json={"data": {"access_token": "synthetic-token"}})))
    monkeypatch.setattr(mediahelp_usecases, "set_mediahelp_token", set_token)
    writes = _patch_env_writes(monkeypatch)

    result = await mediahelp_usecases.login({"username": "audit-user", "password": "synthetic-password"})

    assert result["ok"] is False
    assert result["code"] == "MEDIAHELP_TOKEN_STORE_FAILED"
    assert "写 token 失败" in result["detail"] and "不算登录失败" in result["detail"]
    assert "synthetic-token" not in str(result)
    # token 没写进运行时：不写 .env，不发「登录成功」也不发「登录失败」通知
    assert writes == []
    assert notifications == []


@pytest.mark.asyncio
async def test_admin_test_stops_with_the_store_failure_when_the_refresh_login_cannot_store_the_token(monkeypatch):
    from unittest.mock import AsyncMock

    import httpx

    class _FakeSettings:
        MEDIAHELP_TOKEN = ""
        MEDIAHELP_LOGIN_USERNAME = "saved-user"
        MEDIAHELP_LOGIN_PASSWORD = "saved-secret"

    async def _probe(*_args, **_kwargs):
        raise AssertionError("token 没写进去时不该再探测订阅列表")

    notifications = _patch_login_http(monkeypatch, AsyncMock(return_value=httpx.Response(200, json={"data": {"access_token": "synthetic-token"}})))
    monkeypatch.setattr(mediahelp_usecases, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(mediahelp_usecases, "have_token", lambda: False)
    monkeypatch.setattr(mediahelp_usecases, "set_mediahelp_token", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(mediahelp_usecases, "mh_request_json", _probe)
    writes = _patch_env_writes(monkeypatch)

    result = await mediahelp_usecases.test()

    assert result["ok"] is False
    assert result["code"] == "MEDIAHELP_TOKEN_STORE_FAILED"
    assert writes == []
    assert notifications == []


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["connect_error", "http_503"])
async def test_admin_test_probe_unreachable_has_the_same_code(monkeypatch, failure):
    import httpx

    class _FakeSettings:
        MEDIAHELP_TOKEN = "saved-token"

    async def _mh_request_json(method, url, **kwargs):  # type: ignore[no-untyped-def]
        if failure == "connect_error":
            raise httpx.ConnectError("synthetic connect error")
        return 503, None, "HTTP 503", "unavailable"

    monkeypatch.setattr(mediahelp_usecases, "get_mediahelp_base", lambda: "https://mediahelp.example")
    monkeypatch.setattr(mediahelp_usecases, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(mediahelp_usecases, "have_token", lambda: True)
    monkeypatch.setattr(mediahelp_usecases, "mh_request_json", _mh_request_json)

    result = await mediahelp_usecases.test()

    assert result["ok"] is False
    assert result["code"] == "MEDIAHELP_UNREACHABLE"
    assert "连不上" in result["detail"]
