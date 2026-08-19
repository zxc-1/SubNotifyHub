from __future__ import annotations

import base64
import hashlib

import pytest


class _FakeHandshakeResponse:
    status_code = 200

    def json(self) -> dict[str, object]:
        server_pub = bytes.fromhex("0909090909090909090909090909090909090909090909090909090909090940")
        return {
            "success": True,
            "data": {
                "cid": "cid-test",
                "server_pub": base64.b64encode(server_pub).decode("ascii"),
                "expires_at": 1_800_000_000,
            },
        }


class _FakeHandshakeClient:
    def __init__(self) -> None:
        self.posted_json: dict[str, object] | None = None

    def post(self, _url: str, *, json: dict[str, object]):
        self.posted_json = json
        return _FakeHandshakeResponse()


def test_hdhive_signed_api_matches_wasm_signature_sample() -> None:
    from tg_bot.features.hdhive.signed_api import derive_hdhive_signing_key, sign_hdhive_request

    private_key = bytes(range(1, 33))
    server_pub = bytes.fromhex("0909090909090909090909090909090909090909090909090909090909090940")
    cid = "cid-test"

    key = derive_hdhive_signing_key(private_key=private_key, server_pub=server_pub, cid=cid)
    assert key.hex() == "dbcac4ba662992e3683581d805499ee235c3d2a32ce575386e69310d518f5b5c"

    sig = sign_hdhive_request(
        signing_key=key,
        method="POST",
        path="/api/customer/user/checkin",
        ts="1234567890",
        nonce="00112233445566778899aabbccddeeff",
        body=b"{}",
        cid=cid,
        user_id="42",
    )

    assert sig == "aef4b2e8e747dcdefd92dd3cd031d027dd7b5311ef12c3b61efd98c7bee951f9"


def test_hdhive_secure_handshake_sends_login_bind_token(monkeypatch) -> None:
    from tg_bot.features.hdhive import signed_api

    client = _FakeHandshakeClient()
    monkeypatch.setattr(signed_api, "generate_x25519_private_key", lambda: bytes(range(1, 33)))
    monkeypatch.setattr(signed_api.time, "time", lambda: 1234.567)

    session = signed_api.handshake_secure_session(
        client=client,
        user_agent="Mozilla/5.0 test",
        accept_language="zh-CN",
        bind_token="bind-secret-value",
    )

    assert session.cid == "cid-test"
    assert client.posted_json is not None
    assert client.posted_json["bind_token"] == "bind-secret-value"
    assert client.posted_json["ts"] == 1_234_567
    pow_nonce = str(client.posted_json["pow_nonce"])
    pow_input = f"{client.posted_json['client_pub']}:{client.posted_json['ts']}:{pow_nonce}"
    assert hashlib.sha256(pow_input.encode("utf-8")).hexdigest().startswith("0000")


def test_checkin_login_keeps_bind_token_outside_cookie_entries(monkeypatch) -> None:
    from tg_bot.features.hdhive import auth, checkin

    monkeypatch.setattr(
        auth,
        "_do_login",
        lambda *_args, **_kwargs: ("session-token", {"token": "session-token"}),
    )
    monkeypatch.setattr(
        auth,
        "_do_login_with_bind_token",
        lambda *_args, **_kwargs: (
            "session-token",
            {"token": "session-token"},
            "bind-secret-value",
        ),
    )

    cookies = checkin._login_get_cookies(username="user@example.com", password="secret123")

    assert cookies == {"token": "session-token"}
    assert cookies is not None
    assert getattr(cookies, "bind_token", "") == "bind-secret-value"
    assert "bind_token" not in cookies


def test_checkin_signed_api_forwards_login_bind_token_to_handshake(monkeypatch) -> None:
    from tg_bot.features.hdhive import checkin, signed_api

    captured: dict[str, str] = {}

    def _handshake(*, client, user_agent: str, accept_language: str, bind_token: str = ""):
        captured["bind_token"] = bind_token
        return signed_api.HDHiveSecureSession(cid="cid-test", signing_key=b"k" * 32, expires_at=1_800_000_000)

    class _FakeSignedCheckinResponse:
        status_code = 200

        def json(self) -> dict[str, object]:
            return {
                "success": False,
                "message": "签到失败",
                "description": "你已经签到过了，明天再来吧",
                "code": "400",
            }

    class _FakeSignedCheckinClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def post(self, *args, **kwargs) -> _FakeSignedCheckinResponse:
            return _FakeSignedCheckinResponse()

    monkeypatch.setattr(signed_api, "handshake_secure_session", _handshake)
    monkeypatch.setattr(signed_api, "signed_request_headers", lambda **_kwargs: {})
    monkeypatch.setattr(checkin.httpx, "Client", _FakeSignedCheckinClient)

    cookies = checkin._HDHiveSessionCookies(
        {"token": "session-token"},
        bind_token="bind-secret-value",
    )
    result = checkin._checkin_via_signed_api(cookies=cookies)

    assert result is not None
    assert result["kind"] == "already"
    assert captured["bind_token"] == "bind-secret-value"


def test_checkin_signed_api_does_not_report_http_401_as_success(monkeypatch) -> None:
    from tg_bot.features.hdhive import checkin, signed_api

    class _FakeUnauthorizedResponse:
        status_code = 401

        def json(self) -> dict[str, object]:
            return {"code": 401, "message": "请先登录"}

    class _FakeUnauthorizedClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def post(self, *args, **kwargs) -> _FakeUnauthorizedResponse:
            return _FakeUnauthorizedResponse()

    monkeypatch.setattr(
        signed_api,
        "handshake_secure_session",
        lambda **_kwargs: signed_api.HDHiveSecureSession(
            cid="cid-test",
            signing_key=b"k" * 32,
            expires_at=1_800_000_000,
        ),
    )
    monkeypatch.setattr(signed_api, "signed_request_headers", lambda **_kwargs: {})
    monkeypatch.setattr(checkin.httpx, "Client", _FakeUnauthorizedClient)

    result = checkin._checkin_via_signed_api(
        cookies=checkin._HDHiveSessionCookies(
            {"token": "session-token"},
            bind_token="bind-secret-value",
        )
    )

    assert result is not None
    assert result["ok"] is False
    assert result["kind"] == "failed"
    assert result["http_status"] == 401
    assert result["message"] == "请先登录"


def test_checkin_signed_api_marks_http_428_as_challenge_required(monkeypatch) -> None:
    from tg_bot.features.hdhive import checkin, signed_api

    class _FakeChallengeResponse:
        status_code = 428

        def json(self) -> dict[str, object]:
            return {"code": 428, "message": "检测到高频操作，请先完成人机验证"}

    class _FakeChallengeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def post(self, *args, **kwargs) -> _FakeChallengeResponse:
            return _FakeChallengeResponse()

    monkeypatch.setattr(
        signed_api,
        "handshake_secure_session",
        lambda **_kwargs: signed_api.HDHiveSecureSession(
            cid="cid-test",
            signing_key=b"k" * 32,
            expires_at=1_800_000_000,
        ),
    )
    monkeypatch.setattr(signed_api, "signed_request_headers", lambda **_kwargs: {})
    monkeypatch.setattr(checkin.httpx, "Client", _FakeChallengeClient)

    result = checkin._checkin_via_signed_api(
        cookies=checkin._HDHiveSessionCookies(
            {"token": "session-token"},
            bind_token="bind-secret-value",
        )
    )

    assert result is not None
    assert result["ok"] is False
    assert result["kind"] == "challenge_required"
    assert result["http_status"] == 428
    assert result["message"] == "检测到高频操作，请先完成人机验证"
    assert "安全风控" in result["description"]


@pytest.mark.parametrize(
    "message",
    ["请先完成人机验证", "检测到高频操作，请稍后再试"],
)
def test_checkin_account_stops_before_legacy_action_for_challenge_text(monkeypatch, message: str) -> None:
    from tg_bot.features.hdhive import checkin

    monkeypatch.setattr(
        checkin,
        "_login_get_cookies",
        lambda **_kwargs: checkin._HDHiveSessionCookies(
            {"token": "session-token"},
            bind_token="bind-secret-value",
        ),
    )
    monkeypatch.setattr(checkin, "_parse_checkin_args", lambda: [False])
    monkeypatch.setattr(
        checkin,
        "_checkin_via_signed_api",
        lambda **_kwargs: {
            "ok": False,
            "kind": "failed",
            "message": message,
            "http_status": 400,
        },
    )
    monkeypatch.setattr(
        checkin,
        "_primary_checkin_action_id",
        lambda: (_ for _ in ()).throw(AssertionError("安全风控后不应回退旧 Server Action")),
    )

    result = checkin.checkin_account(username="user@example.com", password="secret123")

    assert result["ok"] is False
    assert result["kind"] == "challenge_required"
    assert result["message"] == message
    assert result["http_status"] == 400


def test_checkin_normalize_treats_signed_api_already_response_as_already() -> None:
    from tg_bot.features.hdhive.checkin import _normalize_checkin_payload

    result = _normalize_checkin_payload(
        {
            "success": False,
            "message": "签到失败",
            "description": "你已经签到过了，明天再来吧",
            "code": "400",
        }
    )

    assert result["ok"] is True
    assert result["kind"] == "already"
    assert result["message"] == "already_checked_in"


def test_checkin_normalize_replaces_nested_failure_message_for_already_response() -> None:
    from tg_bot.features.hdhive.checkin import _normalize_checkin_payload

    result = _normalize_checkin_payload(
        {
            "error": {
                "success": False,
                "message": "签到失败",
                "description": "你已经签到过了，明天再来吧",
                "code": "400",
            }
        }
    )

    assert result["ok"] is True
    assert result["kind"] == "already"
    assert result["message"] == "already_checked_in"
