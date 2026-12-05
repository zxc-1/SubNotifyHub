from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest


class _CookieJar(dict[str, str]):
    def get(self, key: str, default: Any = None) -> Any:  # type: ignore[override]
        return super().get(key, default)


class _FakeResponse:
    def __init__(self, *, status_code: int, headers: dict[str, str], text: str, cookies: dict[str, str]) -> None:
        self.status_code = status_code
        self.headers = httpx.Headers(headers)
        self.text = text
        self.cookies = _CookieJar(cookies)


class _FakeLoginClient:
    posted_payload: list[Any] | None = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def __enter__(self) -> "_FakeLoginClient":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    def get(self, *args: Any, **kwargs: Any) -> _FakeResponse:
        # 真登录页是 Next.js 页面，引用 /_next/ 的脚本；认不出时不发账号密码（见 test_hdhive_domain_re0.py）
        return _FakeResponse(
            status_code=200,
            headers={"set-cookie": "hdh_sa_token=preheat; Path=/; HttpOnly"},
            text='<html><head><script src="/_next/static/chunks/main-app.js"></script></head><body>login page</body></html>',
            cookies={"hdh_sa_token": "preheat"},
        )

    def post(self, *args: Any, **kwargs: Any) -> _FakeResponse:
        _FakeLoginClient.posted_payload = json.loads(str(kwargs.get("content") or "[]"))
        return _FakeResponse(
            status_code=200,
            headers={"content-type": "text/x-component", "set-cookie": "hdh_sa_token=preheat2; Path=/; HttpOnly"},
            text='1:"{\\"username\\":\\"user@example.com\\"}"',
            cookies={"hdh_sa_token": "preheat2"},
        )


def test_do_login_once_does_not_treat_hdh_sa_token_as_authenticated_session(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import auth

    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(auth.httpx, "Client", _FakeLoginClient)

    token, cookies, diag = auth._do_login_once(
        username="user@example.com",
        password="secret123",
        action_id="601b3d756d92fd06665db124f6a4781e6b8ebb4b91",
        action_id_source="test",
        router_tree_kind="auth_safe",
        ua_kind="desktop",
        redirect_path="/",
        timeout_sec=8.0,
    )

    assert token is None
    assert diag.ok is False
    assert cookies == {"hdh_sa_token": "preheat2"}


def test_do_login_once_sends_base64_password_transport_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import auth

    _FakeLoginClient.posted_payload = None
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(HDHIVE_TOKEN_COOKIE_NAME="token"))
    monkeypatch.setattr(auth.httpx, "Client", _FakeLoginClient)

    auth._do_login_once(
        username="user@example.com",
        password="secret123",
        action_id="601b3d756d92fd06665db124f6a4781e6b8ebb4b91",
        action_id_source="test",
        router_tree_kind="auth_safe",
        ua_kind="desktop",
        redirect_path="/",
        timeout_sec=8.0,
    )

    assert _FakeLoginClient.posted_payload == [
        {"username": "user@example.com", "password": "c2VjcmV0MTIz", "password_transport": "base64"},
        "/",
    ]


class _FakePreheatFailLoginClient(_FakeLoginClient):
    def get(self, *args: Any, **kwargs: Any) -> _FakeResponse:
        raise httpx.ConnectError("[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol")

    def post(self, *args: Any, **kwargs: Any) -> _FakeResponse:
        return _FakeResponse(
            status_code=200,
            headers={"content-type": "text/x-component", "set-cookie": "token=session-token; Path=/; HttpOnly"},
            text="ok",
            cookies={"token": "session-token"},
        )


class _FakeBoundLoginClient(_FakeLoginClient):
    def post(self, *args: Any, **kwargs: Any) -> _FakeResponse:
        return _FakeResponse(
            status_code=200,
            headers={"content-type": "text/x-component", "set-cookie": "token=session-token; Path=/; HttpOnly"},
            text='1:{"redirectUrl":"/","bindSecret":"bind-secret-value"}',
            cookies={"token": "session-token"},
        )


class _FakeWrappedBoundLoginClient(_FakeLoginClient):
    def post(self, *args: Any, **kwargs: Any) -> _FakeResponse:
        return _FakeResponse(
            status_code=200,
            headers={"content-type": "text/x-component", "set-cookie": "token=session-token; Path=/; HttpOnly"},
            text='1:"{\\"result\\":[{\\"redirectUrl\\":\\"/\\",\\"bindSecret\\":\\"wrapped-bind-secret\\"}]}"',
            cookies={"token": "session-token"},
        )


class _FakeMalformedBoundLoginClient(_FakeLoginClient):
    def post(self, *args: Any, **kwargs: Any) -> _FakeResponse:
        return _FakeResponse(
            status_code=200,
            headers={"content-type": "text/x-component", "set-cookie": "token=session-token; Path=/; HttpOnly"},
            text='1:{"result":{"bindSecret":"unparsed-bind-secret"}',
            cookies={"token": "session-token"},
        )


def test_do_login_once_preserves_bind_secret_outside_cookies_and_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import auth

    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(HDHIVE_TOKEN_COOKIE_NAME="token"))
    monkeypatch.setattr(auth.httpx, "Client", _FakeBoundLoginClient)

    token, cookies, bind_token, diag = auth._do_login_once_with_bind_token(
        username="user@example.com",
        password="secret123",
        action_id="60fa90cd12ef820cb5702d72ba8d0e906c94cc15b9",
        action_id_source="test",
        router_tree_kind="auth_safe",
        ua_kind="desktop",
        redirect_path="/",
        timeout_sec=8.0,
    )

    assert token == "session-token"
    assert cookies == {"token": "session-token"}
    assert bind_token == "bind-secret-value"
    assert "bind-secret-value" not in diag.response_preview
    assert "[REDACTED]" in diag.response_preview


def test_do_login_once_extracts_bind_secret_from_wrapped_flight_value(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import auth

    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(HDHIVE_TOKEN_COOKIE_NAME="token"))
    monkeypatch.setattr(auth.httpx, "Client", _FakeWrappedBoundLoginClient)

    token, cookies, bind_token, diag = auth._do_login_once_with_bind_token(
        username="user@example.com",
        password="secret123",
        action_id="60fa90cd12ef820cb5702d72ba8d0e906c94cc15b9",
        action_id_source="test",
        router_tree_kind="auth_safe",
        ua_kind="desktop",
        redirect_path="/",
        timeout_sec=8.0,
    )

    assert token == "session-token"
    assert cookies == {"token": "session-token"}
    assert bind_token == "wrapped-bind-secret"
    assert "wrapped-bind-secret" not in diag.response_preview
    assert "[REDACTED]" in diag.response_preview


def test_do_login_once_redacts_unparsed_bind_secret_from_diagnostics(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import auth

    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(HDHIVE_TOKEN_COOKIE_NAME="token"))
    monkeypatch.setattr(auth.httpx, "Client", _FakeMalformedBoundLoginClient)

    token, cookies, bind_token, diag = auth._do_login_once_with_bind_token(
        username="user@example.com",
        password="secret123",
        action_id="60fa90cd12ef820cb5702d72ba8d0e906c94cc15b9",
        action_id_source="test",
        router_tree_kind="auth_safe",
        ua_kind="desktop",
        redirect_path="/",
        timeout_sec=8.0,
    )

    assert token == "session-token"
    assert cookies == {"token": "session-token"}
    assert bind_token == ""
    assert "unparsed-bind-secret" not in diag.response_preview
    assert "[REDACTED]" in diag.response_preview


def test_do_login_with_bind_token_preserves_successful_attempt_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import auth

    monkeypatch.setattr(
        auth,
        "get_settings",
        lambda: SimpleNamespace(
            HDHIVE_TOKEN_COOKIE_NAME="token",
            HDHIVE_LOGIN_TIMEOUT_SEC=8.0,
            HDHIVE_LOGIN_ACTION_ID_OVERRIDE="test-action",
        ),
    )
    monkeypatch.setattr(auth, "get_last_good_login_fingerprint", lambda: None)
    monkeypatch.setattr(auth, "get_login_action_id", lambda *, force_refresh: "test-action")
    monkeypatch.setattr(auth, "set_last_good_login_fingerprint", lambda _fingerprint: None)
    monkeypatch.setattr(auth.httpx, "Client", _FakeBoundLoginClient)

    token, cookies, bind_token = auth._do_login_with_bind_token(
        "user@example.com",
        "secret123",
        redirect_path="/",
    )

    assert token == "session-token"
    assert cookies == {"token": "session-token"}
    assert bind_token == "bind-secret-value"


def test_do_login_once_sends_no_credentials_when_preheat_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    """打不开登录页时认不出是不是 HDHive：不发账号密码（原来照样发）。日志写法见 test_hdhive_domain_re0.py。"""

    from tg_bot.features.hdhive import auth

    posted: list[Any] = []

    class _RecordingPreheatFailClient(_FakePreheatFailLoginClient):
        def post(self, *args: Any, **kwargs: Any) -> _FakeResponse:
            posted.append(kwargs.get("content"))
            return super().post(*args, **kwargs)

    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(HDHIVE_TOKEN_COOKIE_NAME="token"))
    monkeypatch.setattr(auth.httpx, "Client", _RecordingPreheatFailClient)

    with pytest.raises(auth._LoginPageNotRecognized) as caught:
        auth._do_login_once(
            username="user@example.com",
            password="secret123",
            action_id="601b3d756d92fd06665db124f6a4781e6b8ebb4b91",
            action_id_source="test",
            router_tree_kind="auth_safe",
            ua_kind="desktop",
            redirect_path="/",
            timeout_sec=8.0,
        )

    assert posted == []
    assert "ConnectError" in caught.value.reason
    assert isinstance(caught.value.error, httpx.ConnectError)


def test_login_discovery_loads_route_chunks_from_next_flight_html() -> None:
    from tg_bot.features.hdhive import discovery_login

    html = 'self.__next_f.push([1,"1c:I[2736,[\\"72\\",\\"static/chunks/app/(auth)/login/page-41bc.js\\"],\\"default\\"]"])'

    assert "/_next/static/chunks/app/(auth)/login/page-41bc.js" in discovery_login._load_login_chunks(
        html=html,
        build_id=None,
    )
