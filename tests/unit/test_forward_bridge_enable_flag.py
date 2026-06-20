from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from forward_bridge import config
from forward_bridge.auth import set_mediahelp_token
from forward_bridge.auth_state import MediaHelpAuthState, bind_mediahelp_state, get_mediahelp_state
from forward_bridge.route_dependencies import ensure_enabled


def test_forward_bridge_enabled_fails_closed_when_settings_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "_cur_settings", lambda: (_ for _ in ()).throw(RuntimeError("settings unavailable")))

    assert config.get_forward_bridge_enabled() is False


def test_forward_bridge_dependency_rejects_when_enabled_flag_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("forward_bridge.route_dependencies.get_forward_bridge_enabled", lambda: False)

    with pytest.raises(HTTPException) as exc:
        ensure_enabled()

    assert exc.value.status_code == 503


def test_mediahelp_token_setter_honors_persist_false(tmp_path) -> None:
    old_state = get_mediahelp_state()
    state_file = tmp_path / "forward_mediahelp_state.json"
    bind_mediahelp_state(MediaHelpAuthState(state_file=state_file))
    try:
        assert set_mediahelp_token("abc-token", persist=False, source="unit") is True
        assert state_file.exists() is False
        assert get_mediahelp_state().token == "Bearer abc-token"
    finally:
        bind_mediahelp_state(old_state)


def test_forward_bridge_config_respects_string_false_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        config,
        "_cur_settings",
        lambda: SimpleNamespace(
            FORWARD_BRIDGE_ENABLED="false",
            FORWARD_BRIDGE_DEBUG="false",
            ENABLE_SEASON_FILTER="false",
        ),
    )

    assert config.get_forward_bridge_enabled() is False
    assert config.get_forward_bridge_debug() is False
    assert config.get_enable_season_filter() is False
