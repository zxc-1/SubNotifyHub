"""get_admin_user_ws 握手鉴权单元测试。"""

from __future__ import annotations

from core.websocket.auth import WS_CLOSE_UNAUTHORIZED, get_admin_user_ws


class _WSWithSession:
    def __init__(self, session: dict | None) -> None:
        if session is not None:
            self.session = session


def test_logged_in_returns_user() -> None:
    ws = _WSWithSession({"admin_logged_in": "admin"})
    assert get_admin_user_ws(ws) == "admin"


def test_not_logged_in_returns_none() -> None:
    ws = _WSWithSession({})
    assert get_admin_user_ws(ws) is None


def test_missing_session_returns_none() -> None:
    # session 属性缺失（SessionMiddleware 未覆盖）应安全返回 None
    ws = _WSWithSession(None)
    assert get_admin_user_ws(ws) is None


def test_close_code_constant() -> None:
    assert WS_CLOSE_UNAUTHORIZED == 4401
