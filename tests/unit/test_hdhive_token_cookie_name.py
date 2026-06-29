from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest


def test_hdhive_default_token_cookie_name_matches_current_site(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import auth

    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace())

    assert auth.build_token_cookies("jwt") == {"token": "jwt"}


def test_settings_exposes_hdhive_token_cookie_name() -> None:
    from settings.core import BaseSettingsCore

    settings = BaseSettingsCore()

    assert settings.HDHIVE_TOKEN_COOKIE_NAME == "token"


def _use_custom_cookie_name(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import auth

    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(HDHIVE_TOKEN_COOKIE_NAME="auth_token"))


def test_hdhive_http_session_uses_configured_token_cookie_name(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import client

    _use_custom_cookie_name(monkeypatch)
    monkeypatch.setattr(client, "get_token", lambda: "jwt")

    session = client._get_session()

    assert session is not None
    try:
        assert session.cookies.get("auth_token") == "jwt"
        assert session.cookies.get("token") is None
    finally:
        session.close()


def test_hdhive_cipher_discovery_uses_configured_token_cookie_name(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import cipher_action

    captured: dict[str, Any] = {}
    _use_custom_cookie_name(monkeypatch)
    monkeypatch.setattr(cipher_action, "get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(cipher_action, "get_token", lambda: "jwt")
    monkeypatch.setattr(cipher_action, "_cache_get_last", lambda _kind, _route_kind: None)
    monkeypatch.setattr(cipher_action, "_cache_set_last", lambda **_kwargs: None)

    def _discover(**kwargs: Any) -> SimpleNamespace:
        captured.update(kwargs)
        return SimpleNamespace(action_id="action-id", build_id=None, score=1, ts=1)

    monkeypatch.setattr(cipher_action, "discover_resource_cipher_action_id", _discover)

    action_id = cipher_action.get_cipher_action_id(kind="encrypt", referer_path="/resource/demo")

    assert action_id == "action-id"
    assert captured["cookies"] == {"auth_token": "jwt"}


def test_hdhive_unlock_discovery_uses_configured_token_cookie_name(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import unlock_action

    captured: dict[str, Any] = {}
    _use_custom_cookie_name(monkeypatch)
    monkeypatch.setattr(unlock_action, "get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(unlock_action, "get_token", lambda: "jwt")
    monkeypatch.setattr(unlock_action, "_cache_get_last", lambda _kind: None)
    monkeypatch.setattr(unlock_action, "_cache_set_last", lambda **_kwargs: None)

    def _discover(**kwargs: Any) -> SimpleNamespace:
        captured.update(kwargs)
        return SimpleNamespace(action_id="action-id", build_id=None, score=1, ts=1)

    monkeypatch.setattr(unlock_action, "discover_resource_unlock_action_id", _discover)

    action_id = unlock_action.get_resource_unlock_action_id(referer_path="/resource/demo", slug="demo")

    assert action_id == "action-id"
    assert captured["cookies"] == {"auth_token": "jwt"}


def test_hdhive_resource_url_discovery_uses_configured_token_cookie_name(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.features.hdhive import resource_url_action

    captured: dict[str, Any] = {}
    _use_custom_cookie_name(monkeypatch)
    monkeypatch.setattr(resource_url_action, "get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(resource_url_action, "get_token", lambda: "jwt")
    monkeypatch.setattr(resource_url_action, "_cache_get_last", lambda _kind: None)
    monkeypatch.setattr(resource_url_action, "_cache_set_last", lambda **_kwargs: None)

    def _discover(**kwargs: Any) -> SimpleNamespace:
        captured.update(kwargs)
        return SimpleNamespace(action_id="action-id", build_id=None, score=1, ts=1)

    monkeypatch.setattr(resource_url_action, "discover_resource_url_action_id", _discover)

    action_id = resource_url_action.get_resource_url_action_id(referer_path="/resource/demo", slug="demo")

    assert action_id == "action-id"
    assert captured["cookies"] == {"auth_token": "jwt"}
