"""get_admin_user_ws 握手鉴权单元测试。"""

from __future__ import annotations

import core.websocket.auth as ws_auth
from core.admin_auth import ADMIN_SESSION_VERSION_SESSION_KEY
from core.websocket.auth import WS_CLOSE_UNAUTHORIZED, get_admin_user_ws


class _WSWithSession:
    def __init__(self, session: dict | None) -> None:
        if session is not None:
            self.session = session


class _SessionClearRaises(dict):
    def clear(self) -> None:
        raise RuntimeError("session backend unavailable")


def test_logged_in_returns_user(monkeypatch) -> None:
    monkeypatch.setattr(ws_auth, "load_admin_record", lambda settings=None: {"username": "admin", "password_hash": "hash", "session_version": "v1"})
    ws = _WSWithSession({"admin_logged_in": "admin", ADMIN_SESSION_VERSION_SESSION_KEY: "v1"})
    assert get_admin_user_ws(ws) == "admin"


def test_stale_session_version_returns_none_and_clears_session(monkeypatch) -> None:
    monkeypatch.setattr(ws_auth, "load_admin_record", lambda settings=None: {"username": "admin", "password_hash": "hash", "session_version": "v2"})
    session = {"admin_logged_in": "admin", ADMIN_SESSION_VERSION_SESSION_KEY: "v1"}
    ws = _WSWithSession(session)

    assert get_admin_user_ws(ws) is None
    assert session == {}


def test_get_admin_user_ws_logs_when_stale_session_clear_fails(monkeypatch) -> None:
    monkeypatch.setattr(ws_auth, "load_admin_record", lambda settings=None: {"username": "admin", "password_hash": "hash", "session_version": "v2"})
    warnings: list[dict[str, object]] = []

    class _Logger:
        def warn_once(self, message: str, **kwargs) -> None:
            warnings.append({"message": message, **kwargs})

    monkeypatch.setattr(ws_auth, "logger", _Logger(), raising=False)
    session = _SessionClearRaises({"admin_logged_in": "admin", ADMIN_SESSION_VERSION_SESSION_KEY: "v1"})
    ws = _WSWithSession(session)

    assert get_admin_user_ws(ws) is None
    assert warnings
    assert "session" in str(warnings[0]["message"]).lower()
    assert warnings[0]["reason"] == "RuntimeError"


def test_not_logged_in_returns_none() -> None:
    ws = _WSWithSession({})
    assert get_admin_user_ws(ws) is None


def test_missing_session_returns_none() -> None:
    # session 属性缺失（SessionMiddleware 未覆盖）应安全返回 None
    ws = _WSWithSession(None)
    assert get_admin_user_ws(ws) is None


def test_close_code_constant() -> None:
    assert WS_CLOSE_UNAUTHORIZED == 4401
