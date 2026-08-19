from __future__ import annotations

from types import SimpleNamespace
from typing import Any


class _FakeResponse:
    status_code = 200
    headers = {"X-HDH-RSig": "response-signature"}

    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeClient:
    instances: list["_FakeClient"] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.init_kwargs = kwargs
        self.requests: list[tuple[str, str, dict[str, Any]]] = []
        self.__class__.instances.append(self)

    def __enter__(self) -> "_FakeClient":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.requests.append(("GET", url, kwargs))
        return _FakeResponse({"success": True, "data": {"url": "https://115cdn.com/s/demo"}})

    def post(self, url: str, **kwargs: Any) -> _FakeResponse:
        if url.endswith("/api/public/security/session/handshake"):
            raise AssertionError("handshake should be patched in this test")
        self.requests.append(("POST", url, kwargs))
        return _FakeResponse({"success": True, "data": {"unlocked": True}})


def test_signed_auth_context_preserves_bind_token_outside_cookies_and_caches(monkeypatch) -> None:
    from tg_bot.features.hdhive import auth

    calls = 0

    def _login(*_args: object, **_kwargs: object):
        nonlocal calls
        calls += 1
        return (
            "header.eyJ1c2VyX2lkIjo0Mn0.signature",
            {"token": "header.eyJ1c2VyX2lkIjo0Mn0.signature", "hdh_uid": "42"},
            "bind-secret",
        )

    monkeypatch.setattr(auth, "_get_credentials", lambda: ("user", "password"))
    monkeypatch.setattr(auth, "_do_login_with_bind_token", _login)
    monkeypatch.setattr(auth, "_cached_signed_auth_context", None, raising=False)
    monkeypatch.setattr(auth, "_cached_token", None)
    monkeypatch.setattr(auth, "_cached_exp", 0.0)

    first = auth.get_signed_auth_context()
    second = auth.get_signed_auth_context()

    assert first is not None
    assert first.bind_token == "bind-secret"
    assert first.user_id == "42"
    assert "bind_token" not in first.cookies
    assert second == first
    assert calls == 1


def test_forced_token_refresh_invalidates_cached_signed_context(monkeypatch) -> None:
    from tg_bot.features.hdhive import auth

    stale = auth.HDHiveSignedAuthContext(
        token="stale-token",
        cookies={"token": "stale-token"},
        bind_token="stale-bind",
        user_id="42",
    )
    monkeypatch.setattr(auth, "_cached_signed_auth_context", stale)
    monkeypatch.setattr(auth, "_cached_token", "stale-token")
    monkeypatch.setattr(auth, "_cached_exp", 9_999_999_999.0)
    monkeypatch.setattr(auth, "_get_credentials", lambda: ("user", "password"))
    monkeypatch.setattr(auth, "_do_login", lambda *_args, **_kwargs: ("fresh-token", {"token": "fresh-token"}))
    monkeypatch.setattr(auth, "_parse_jwt_exp", lambda _token: 9_999_999_999.0)

    assert auth.get_token(force_refresh=True) == "fresh-token"
    assert auth._cached_signed_auth_context is None


def test_signed_resource_get_uses_api_path_without_legacy_encrypted_query(monkeypatch) -> None:
    from tg_bot.features.hdhive import service, signed_api

    _FakeClient.instances.clear()
    signed: dict[str, Any] = {}
    context = SimpleNamespace(
        cookies={"token": "session"},
        bind_token="bind-secret",
        user_id="42",
    )

    def _handshake(**kwargs: Any):
        signed["bind_token"] = kwargs["bind_token"]
        return signed_api.HDHiveSecureSession(cid="cid", signing_key=b"k" * 32, expires_at=1_800_000_000)

    def _headers(**kwargs: Any) -> dict[str, str]:
        signed.update(kwargs)
        return {"X-HDH-Sig": "request-signature"}

    monkeypatch.setattr(service.httpx, "Client", _FakeClient)
    monkeypatch.setattr(service, "handshake_secure_session", _handshake)
    monkeypatch.setattr(service, "signed_request_headers", _headers)

    payload = service._call_signed_resource_api(
        context=context,
        operation="url",
        slug="demo",
        encrypted_value="cipher-query",
    )

    client = _FakeClient.instances[-1]
    assert payload == {"success": True, "data": {"url": "https://115cdn.com/s/demo"}}
    assert signed["bind_token"] == "bind-secret"
    assert signed["method"] == "GET"
    assert signed["path"] == "/api/customer/resources/demo/url"
    assert signed["body"] == b""
    assert signed["user_id"] == "42"
    assert client.requests == [
        (
            "GET",
            "https://hdhive.com/api/customer/resources/demo/url",
            {"headers": {"X-HDH-Sig": "request-signature"}},
        )
    ]


def test_signed_resource_unlock_signs_exact_json_body(monkeypatch) -> None:
    from tg_bot.features.hdhive import service, signed_api

    _FakeClient.instances.clear()
    signed: dict[str, Any] = {}
    context = SimpleNamespace(cookies={"token": "session"}, bind_token="bind-secret", user_id="42")

    monkeypatch.setattr(service.httpx, "Client", _FakeClient)
    monkeypatch.setattr(
        service,
        "handshake_secure_session",
        lambda **_kwargs: signed_api.HDHiveSecureSession(cid="cid", signing_key=b"k" * 32, expires_at=1_800_000_000),
    )

    def _headers(**kwargs: Any) -> dict[str, str]:
        signed.update(kwargs)
        return {"X-HDH-Sig": "request-signature"}

    monkeypatch.setattr(service, "signed_request_headers", _headers)

    payload = service._call_signed_resource_api(
        context=context,
        operation="unlock",
        slug="demo",
        encrypted_value="cipher-data",
    )

    client = _FakeClient.instances[-1]
    assert payload == {"success": True, "data": {"unlocked": True}}
    assert signed["method"] == "POST"
    assert signed["path"] == "/api/customer/resources/demo/unlock"
    assert signed["body"] == b'{"data":"cipher-data"}'
    assert client.requests == [
        (
            "POST",
            "https://hdhive.com/api/customer/resources/demo/unlock",
            {"content": b'{"data":"cipher-data"}', "headers": {"X-HDH-Sig": "request-signature"}},
        )
    ]


def test_resource_url_prefers_signed_api_and_accepts_plaintext_data(monkeypatch) -> None:
    from tg_bot.features.hdhive import service

    marker = {"full_url": "https://115cdn.com/s/demo?password=1234"}
    monkeypatch.setattr(service, "_try_signed_resource_api", lambda **_kwargs: marker)
    monkeypatch.setattr(
        service,
        "_try_resource_action_v2",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("resource action discovery must not run")),
    )
    monkeypatch.setattr(
        service,
        "_encrypt_with_fallback",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("legacy API must not run")),
    )

    assert service.get_resource_url("demo", "115") is marker


def test_signed_resource_url_does_not_depend_on_legacy_encrypt_action(monkeypatch) -> None:
    from tg_bot.features.hdhive import service

    marker = {"full_url": "https://115cdn.com/s/demo?password=1234"}
    context = SimpleNamespace(cookies={"token": "session"}, bind_token="bind-secret", user_id="42")
    captured: dict[str, Any] = {}

    monkeypatch.setattr(service, "get_signed_auth_context", lambda: context)
    monkeypatch.setattr(
        service,
        "_encrypt_with_fallback",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("legacy encrypt action must not run")),
    )

    def _call_signed_resource_api(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"success": True, "data": marker}

    monkeypatch.setattr(service, "_call_signed_resource_api", _call_signed_resource_api)

    assert service._try_signed_resource_api(slug="demo", pan_type="115", operation="url") is marker
    assert captured == {
        "context": context,
        "operation": "url",
        "slug": "demo",
        "encrypted_value": "",
    }
