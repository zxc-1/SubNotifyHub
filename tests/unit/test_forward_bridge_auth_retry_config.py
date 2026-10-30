from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest


@pytest.mark.asyncio
async def test_login_mediahelp_reads_retry_config_at_call_time(monkeypatch: pytest.MonkeyPatch) -> None:
    from forward_bridge import auth

    captured: dict[str, Any] = {}

    class FakeResponse:
        status_code = 500
        text = "server error"

        async def aclose(self) -> None:
            return None

    async def fake_request_with_retry(*_args: Any, **kwargs: Any) -> FakeResponse:
        captured.update(kwargs)
        return FakeResponse()

    async def fake_get_http_client() -> SimpleNamespace:
        return SimpleNamespace()

    monkeypatch.setattr(auth, "mh_abs_url", lambda path: f"https://mediahelp.invalid{path}")
    monkeypatch.setattr(auth, "get_http_client", fake_get_http_client)
    monkeypatch.setattr(auth, "async_request_with_retry", fake_request_with_retry)
    monkeypatch.setattr(
        auth,
        "get_retry_config",
        lambda _category: SimpleNamespace(max_retries=7, backoff=(0.0, 0.25)),
    )

    assert (await auth.login_mediahelp_outcome("user", "password")).ok is False

    assert captured["max_attempts"] == 7
    assert captured["backoff"] == (0.0, 0.25)


@pytest.mark.asyncio
async def test_login_mediahelp_updates_runtime_relogin_credentials(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from forward_bridge import auth, auth_state

    state = auth_state.MediaHelpAuthState(state_file=tmp_path / "mediahelp-state.json")
    state.login_username = "old-user"
    state.login_password = "old-pass"
    monkeypatch.setattr(auth_state, "_GLOBAL_STATE", state)

    class FakeResponse:
        status_code = 200
        text = '{"data":{"access_token":"token-1"}}'

        def json(self) -> dict[str, object]:
            return {"data": {"access_token": "token-1"}}

        async def aclose(self) -> None:
            return None

    async def fake_request_with_retry(*_args: Any, **_kwargs: Any) -> FakeResponse:
        return FakeResponse()

    async def fake_get_http_client() -> SimpleNamespace:
        return SimpleNamespace()

    def fake_set_mediahelp_token(*_args: Any, **_kwargs: Any) -> bool:
        return True

    monkeypatch.setattr(auth, "mh_abs_url", lambda path: f"https://mediahelp.invalid{path}")
    monkeypatch.setattr(auth, "get_http_client", fake_get_http_client)
    monkeypatch.setattr(auth, "async_request_with_retry", fake_request_with_retry)
    monkeypatch.setattr(auth, "set_mediahelp_token", fake_set_mediahelp_token)

    assert (await auth.login_mediahelp_outcome("new-user", "new-pass")).ok is True
    assert auth_state.get_mediahelp_state().login_username == "new-user"
    assert auth_state.get_mediahelp_state().login_password == "new-pass"


@pytest.mark.asyncio
async def test_login_mediahelp_returns_false_when_token_store_fails(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from forward_bridge import auth, auth_state

    state = auth_state.MediaHelpAuthState(state_file=tmp_path / "mediahelp-state.json")
    state.login_username = "old-user"
    state.login_password = "old-pass"
    monkeypatch.setattr(auth_state, "_GLOBAL_STATE", state)

    class FakeResponse:
        status_code = 200
        text = '{"data":{"access_token":"token-1"}}'

        def json(self) -> dict[str, object]:
            return {"data": {"access_token": "token-1"}}

        async def aclose(self) -> None:
            return None

    async def fake_request_with_retry(*_args: Any, **_kwargs: Any) -> FakeResponse:
        return FakeResponse()

    async def fake_get_http_client() -> SimpleNamespace:
        return SimpleNamespace()

    monkeypatch.setattr(auth, "mh_abs_url", lambda path: f"https://mediahelp.invalid{path}")
    monkeypatch.setattr(auth, "get_http_client", fake_get_http_client)
    monkeypatch.setattr(auth, "async_request_with_retry", fake_request_with_retry)
    monkeypatch.setattr(auth, "set_mediahelp_token", lambda *_args, **_kwargs: False)

    assert (await auth.login_mediahelp_outcome("new-user", "new-pass")).ok is False
    assert auth_state.get_mediahelp_state().token is None
    assert auth_state.get_mediahelp_state().login_username == "old-user"
    assert auth_state.get_mediahelp_state().login_password == "old-pass"


@pytest.mark.asyncio
async def test_login_mediahelp_ignores_response_close_runtime_error(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from forward_bridge import auth, auth_state

    state = auth_state.MediaHelpAuthState(state_file=tmp_path / "mediahelp-state.json")
    monkeypatch.setattr(auth_state, "_GLOBAL_STATE", state)

    class FakeResponse:
        status_code = 200
        text = '{"data":{"access_token":"token-1"}}'

        def json(self) -> dict[str, object]:
            return {"data": {"access_token": "token-1"}}

        async def aclose(self) -> None:
            raise RuntimeError("close failed")

    async def fake_request_with_retry(*_args: Any, **_kwargs: Any) -> FakeResponse:
        return FakeResponse()

    async def fake_get_http_client() -> SimpleNamespace:
        return SimpleNamespace()

    monkeypatch.setattr(auth, "mh_abs_url", lambda path: f"https://mediahelp.invalid{path}")
    monkeypatch.setattr(auth, "get_http_client", fake_get_http_client)
    monkeypatch.setattr(auth, "async_request_with_retry", fake_request_with_retry)
    monkeypatch.setattr(auth, "set_mediahelp_token", lambda *_args, **_kwargs: True)

    assert (await auth.login_mediahelp_outcome("new-user", "new-pass")).ok is True
    assert auth_state.get_mediahelp_state().login_username == "new-user"
    assert auth_state.get_mediahelp_state().login_password == "new-pass"


def test_persist_mediahelp_token_to_env_returns_false_when_reload_settings_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    import core.storage
    import settings.runtime
    from forward_bridge import auth

    class _State:
        token = "Bearer token-1"

        def init_runtime(self, *, load_disk: bool = True, load_settings: bool = True) -> None:
            return None

    def _reload_raises() -> None:
        raise RuntimeError("settings reload failed")

    monkeypatch.setattr(auth, "get_mediahelp_state", lambda: _State())
    monkeypatch.setattr(core.storage, "update_env_file", lambda _values: True)
    monkeypatch.setattr(settings.runtime, "reload_settings", _reload_raises)

    assert auth.persist_mediahelp_token_to_env(source="unit") is False
