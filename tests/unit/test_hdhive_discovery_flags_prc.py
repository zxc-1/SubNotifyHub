from __future__ import annotations

from types import SimpleNamespace


def test_login_action_discovery_parses_string_false(monkeypatch) -> None:
    from tg_bot.features.hdhive import login_action
    from tg_bot.features.hdhive.constants import LOGIN_ACTION_ID

    monkeypatch.setattr(
        login_action,
        "get_settings",
        lambda: SimpleNamespace(HDHIVE_LOGIN_ACTION_ID_OVERRIDE="", HDHIVE_LOGIN_DISCOVERY_ENABLED="false"),
    )
    monkeypatch.setattr(login_action, "_cache_get_last", lambda: None)
    monkeypatch.setattr(
        login_action,
        "discover_login_action_id",
        lambda: (_ for _ in ()).throw(AssertionError("discovery should stay disabled")),
    )

    assert login_action.get_login_action_id() == LOGIN_ACTION_ID


def test_login_action_cache_ttl_defaults_corrupt_value(monkeypatch) -> None:
    from tg_bot.features.hdhive import login_action

    monkeypatch.setattr(
        login_action,
        "get_settings",
        lambda: SimpleNamespace(HDHIVE_LOGIN_DISCOVERY_TTL_SEC="oops"),
    )

    assert login_action._cache_ttl_sec() == 30 * 86400


def test_cipher_action_discovery_parses_string_false(monkeypatch) -> None:
    from tg_bot.features.hdhive import cipher_action
    from tg_bot.features.hdhive.constants import ENCRYPT_ACTION_ID

    monkeypatch.setattr(
        cipher_action,
        "get_settings",
        lambda: SimpleNamespace(
            HDHIVE_ENCRYPT_ACTION_ID_OVERRIDE="",
            HDHIVE_ENCRYPT_DISCOVERY_ENABLED="false",
        ),
    )
    monkeypatch.setattr(cipher_action, "_cache_get_last", lambda kind, route_kind: None)
    monkeypatch.setattr(cipher_action, "get_token", lambda: "token")
    monkeypatch.setattr(
        cipher_action,
        "discover_resource_cipher_action_id",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("cipher discovery should stay disabled")),
    )

    assert cipher_action.get_cipher_action_id(kind="encrypt", referer_path="/resource/demo") == ENCRYPT_ACTION_ID


def test_cipher_action_cache_ttl_defaults_corrupt_value(monkeypatch) -> None:
    from tg_bot.features.hdhive import cipher_action

    monkeypatch.setattr(
        cipher_action,
        "get_settings",
        lambda: SimpleNamespace(
            HDHIVE_ENCRYPT_DISCOVERY_TTL_SEC="oops",
            HDHIVE_DECRYPT_DISCOVERY_TTL_SEC="bad",
        ),
    )

    assert cipher_action._cache_ttl_sec("encrypt") == 30 * 86400
    assert cipher_action._cache_ttl_sec("decrypt") == 30 * 86400


def test_resource_url_action_discovery_parses_string_false(monkeypatch) -> None:
    from tg_bot.features.hdhive import resource_url_action

    monkeypatch.setattr(
        resource_url_action,
        "get_settings",
        lambda: SimpleNamespace(
            HDHIVE_RESOURCE_URL_ACTION_ID_OVERRIDE="",
            HDHIVE_RESOURCE_URL_DISCOVERY_ENABLED="false",
        ),
    )
    monkeypatch.setattr(resource_url_action, "_cache_get_last", lambda kind: None)
    monkeypatch.setattr(resource_url_action, "get_token", lambda: "token")
    monkeypatch.setattr(
        resource_url_action,
        "discover_resource_url_action_id",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("resource url discovery should stay disabled")),
    )

    assert resource_url_action.get_resource_url_action_id(referer_path="/resource/demo", slug="demo") == ""


def test_resource_url_action_cache_ttl_defaults_corrupt_value(monkeypatch) -> None:
    from tg_bot.features.hdhive import resource_url_action

    monkeypatch.setattr(
        resource_url_action,
        "get_settings",
        lambda: SimpleNamespace(HDHIVE_RESOURCE_URL_DISCOVERY_TTL_SEC="oops"),
    )

    assert resource_url_action._cache_ttl_sec() == 30 * 86400


def test_resource_unlock_action_discovery_parses_string_false(monkeypatch) -> None:
    from tg_bot.features.hdhive import unlock_action

    monkeypatch.setattr(
        unlock_action,
        "get_settings",
        lambda: SimpleNamespace(
            HDHIVE_RESOURCE_UNLOCK_ACTION_ID_OVERRIDE="",
            HDHIVE_RESOURCE_UNLOCK_DISCOVERY_ENABLED="false",
        ),
    )
    monkeypatch.setattr(unlock_action, "_cache_get_last", lambda kind: None)
    monkeypatch.setattr(unlock_action, "get_token", lambda: "token")
    monkeypatch.setattr(
        unlock_action,
        "discover_resource_unlock_action_id",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("resource unlock discovery should stay disabled")),
    )

    assert unlock_action.get_resource_unlock_action_id(referer_path="/resource/demo", slug="demo") == ""


def test_resource_unlock_action_cache_ttl_defaults_corrupt_value(monkeypatch) -> None:
    from tg_bot.features.hdhive import unlock_action

    monkeypatch.setattr(
        unlock_action,
        "get_settings",
        lambda: SimpleNamespace(HDHIVE_RESOURCE_UNLOCK_DISCOVERY_TTL_SEC="oops"),
    )

    assert unlock_action._cache_ttl_sec() == 30 * 86400


def test_checkin_action_discovery_parses_string_false(monkeypatch) -> None:
    from tg_bot.features.hdhive import checkin

    monkeypatch.setattr(
        checkin,
        "get_settings",
        lambda: SimpleNamespace(
            HDHIVE_CHECKIN_ACTION_ID_OVERRIDE="",
            HDHIVE_CHECKIN_DISCOVERY_ENABLED="false",
        ),
    )
    monkeypatch.setattr(checkin, "kv_cache_get_json", lambda key: None)
    monkeypatch.setattr(
        checkin,
        "discover_checkin_action_id",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("checkin discovery should stay disabled")),
    )

    assert checkin._resolve_checkin_action_id(cookies={"token": "token"}) == ""


def test_checkin_action_cache_ttl_defaults_corrupt_value(monkeypatch) -> None:
    from tg_bot.features.hdhive import checkin

    monkeypatch.setattr(
        checkin,
        "get_settings",
        lambda: SimpleNamespace(
            HDHIVE_CHECKIN_ACTION_ID_OVERRIDE="",
            HDHIVE_CHECKIN_DISCOVERY_ENABLED=True,
            HDHIVE_CHECKIN_DISCOVERY_TTL_SEC="oops",
        ),
    )
    monkeypatch.setattr(checkin, "kv_cache_get_json", lambda key: {"action_id": "cached-action", "build_id": "b1"})

    assert checkin._resolve_checkin_action_id(cookies={"token": "token"}) == "cached-action"


def test_checkin_retry_guard_parses_string_false_discovery(monkeypatch) -> None:
    from tg_bot.features.hdhive import checkin

    class _FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def post(self, *args, **kwargs):
            return SimpleNamespace(status_code=500, headers={"content-type": "text/html"}, text="bad action")

    monkeypatch.setattr(
        checkin,
        "get_settings",
        lambda: SimpleNamespace(HDHIVE_CHECKIN_DISCOVERY_ENABLED="false", HDHIVE_CHECKIN_ACTION_ID_OVERRIDE=""),
    )
    monkeypatch.setattr(checkin, "_login_get_cookies", lambda username, password: {"token": "token"})
    monkeypatch.setattr(checkin, "_parse_checkin_args", lambda: [False])
    monkeypatch.setattr(checkin, "_primary_checkin_action_id", lambda: "pinned-action")
    monkeypatch.setattr(checkin.httpx, "Client", _FakeClient)
    monkeypatch.setattr(checkin, "_parse_flight_payload", lambda text: {"raw": text})
    monkeypatch.setattr(checkin, "_looks_like_action_mismatch", lambda resp, payload: True)
    monkeypatch.setattr(
        checkin,
        "_resolve_checkin_action_id",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("checkin discovery retry should stay disabled")),
    )

    result = checkin.checkin_account(username="u", password="p")

    assert result["ok"] is False
    assert result["message"] == "action_id_mismatch"
