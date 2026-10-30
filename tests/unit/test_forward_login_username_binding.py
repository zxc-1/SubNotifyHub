"""Forward 测试登录：已配置 MEDIAHELP_LOGIN_USERNAME 时只允许该账号，不一致在请求上游之前 401。"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from forward_bridge import config as forward_config
from forward_bridge import routes
from forward_bridge.auth import set_mediahelp_token
from forward_bridge.auth_state import MediaHelpAuthState, bind_mediahelp_state, get_mediahelp_state
from tests.helpers.mediahelp_login import patch_mediahelp_login

_ORIGINAL_TOKEN = "Bearer original-shared-token"


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@contextlib.contextmanager
def _capture(name: str):
    handler = _Capture()
    base = logging.getLogger(name)
    old_level, old_propagate = base.level, base.propagate
    base.addHandler(handler)
    base.setLevel(logging.DEBUG)
    base.propagate = False
    try:
        yield handler.records
    finally:
        base.removeHandler(handler)
        base.setLevel(old_level)
        base.propagate = old_propagate


def _request(username: str, password: str = "pw-1") -> MagicMock:
    request = MagicMock()
    request.form = AsyncMock(return_value={"username": username, "password": password})
    return request


@pytest.fixture
def deps(monkeypatch: pytest.MonkeyPatch, tmp_path) -> SimpleNamespace:
    old_state = get_mediahelp_state()
    bind_mediahelp_state(MediaHelpAuthState(state_file=tmp_path / "forward_mediahelp_state.json"))
    set_mediahelp_token(_ORIGINAL_TOKEN, persist=False, source="unit")

    async def _login(_username: str, _password: str) -> bool:
        # 模拟真实 login_mediahelp 的副作用：登录成功会改写共享 token
        set_mediahelp_token("hijacked-token", persist=False, source="unit")
        return True

    ns = SimpleNamespace(
        login=AsyncMock(side_effect=_login),
        notify=AsyncMock(return_value=None),
        persist=MagicMock(return_value=True),
        refresh=AsyncMock(return_value=None),
    )
    monkeypatch.setattr(routes, "get_mediahelp_base", lambda: "http://mediahelp.local")
    patch_mediahelp_login(monkeypatch, ns.login)
    monkeypatch.setattr(routes, "notify_mediahelp", ns.notify)
    monkeypatch.setattr(routes, "persist_mediahelp_token_to_env", ns.persist)
    monkeypatch.setattr(routes, "refresh_sub_cache", ns.refresh)
    yield ns
    bind_mediahelp_state(old_state)


def _bind_username(monkeypatch: pytest.MonkeyPatch, value: object) -> None:
    monkeypatch.setattr(forward_config, "_cur_settings", lambda: SimpleNamespace(MEDIAHELP_LOGIN_USERNAME=value))


def test_mismatched_username_rejected_before_upstream(monkeypatch: pytest.MonkeyPatch, deps: SimpleNamespace) -> None:
    _bind_username(monkeypatch, "admin")

    with _capture("forward_bridge.routes") as records:
        response = asyncio.run(routes.handle_login_access_token(_request("intruder")))

    assert response.status_code == 401
    deps.login.assert_not_awaited()
    deps.notify.assert_not_awaited()
    deps.persist.assert_not_called()
    deps.refresh.assert_not_awaited()
    assert get_mediahelp_state().token == _ORIGINAL_TOKEN
    assert any(record.levelno == logging.WARNING and "MEDIAHELP_LOGIN_USERNAME" in record.getMessage() for record in records)


def test_mismatch_body_matches_upstream_login_failure(monkeypatch: pytest.MonkeyPatch, deps: SimpleNamespace) -> None:
    _bind_username(monkeypatch, "admin")
    rejected = asyncio.run(routes.handle_login_access_token(_request("intruder")))

    deps.login.side_effect = None
    deps.login.return_value = False
    failed = asyncio.run(routes.handle_login_access_token(_request("admin")))

    assert failed.status_code == rejected.status_code == 401
    assert json.loads(rejected.body) == json.loads(failed.body)


def test_matching_username_logs_in_normally(monkeypatch: pytest.MonkeyPatch, deps: SimpleNamespace) -> None:
    _bind_username(monkeypatch, " admin ")

    response = asyncio.run(routes.handle_login_access_token(_request(" admin ")))

    assert response.status_code == 200
    deps.login.assert_awaited_once_with("admin", "pw-1")
    deps.persist.assert_called_once_with(source="forward_test_login")
    deps.notify.assert_awaited_once()


@pytest.mark.parametrize("unset", ["", None, "   "])
def test_unconfigured_username_keeps_previous_behavior(monkeypatch: pytest.MonkeyPatch, deps: SimpleNamespace, unset: object) -> None:
    _bind_username(monkeypatch, unset)

    response = asyncio.run(routes.handle_login_access_token(_request("anyone")))

    assert response.status_code == 200
    deps.login.assert_awaited_once_with("anyone", "pw-1")
