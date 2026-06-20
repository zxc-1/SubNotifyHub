from __future__ import annotations

from types import SimpleNamespace

from ports.settings_provider import bind_settings_provider, reset_settings_provider
from settings.all import Settings
from tg_bot.app.auth import _is_authorized, _normalize_allowed_chat_ids


def test_settings_parses_negative_allowed_chat_ids() -> None:
    settings = Settings(_env_file=None, TG_BOT_ALLOWED_CHAT_IDS="-1001234567890,-42,77")  # type: ignore[call-arg]

    assert settings.TG_BOT_ALLOWED_CHAT_IDS == [-1001234567890, -42, 77]


def test_normalize_allowed_chat_ids_keeps_negative_group_ids() -> None:
    assert _normalize_allowed_chat_ids("-1001234567890, -42, 77, 0") == {-1001234567890, -42, 77}


def test_group_chat_allowlist_accepts_negative_chat_id() -> None:
    token = bind_settings_provider(
        lambda: SimpleNamespace(
            TG_BOT_INBOUND_ENABLED=True,
            TG_BOT_ALLOWED_USER_IDS=[123],
            TG_BOT_ALLOWED_CHAT_IDS="-1001234567890",
        )
    )
    try:
        assert _is_authorized(user_id=123, chat_type="supergroup", chat_id=-1001234567890) == (True, {123})
    finally:
        reset_settings_provider(token)


def test_empty_chat_allowlist_roundtrip_stays_unconfigured() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec

    encoded = AdminConfigEnvCodec().to_env_value([], env_key="TG_BOT_ALLOWED_CHAT_IDS")
    settings = Settings(
        _env_file=None,
        TG_BOT_INBOUND_ENABLED=True,
        TG_BOT_ALLOWED_USER_IDS="123",
        TG_BOT_ALLOWED_CHAT_IDS=encoded,
    )  # type: ignore[call-arg]

    token = bind_settings_provider(lambda: settings)
    try:
        assert encoded == "[]"
        assert settings.TG_BOT_ALLOWED_CHAT_IDS == []
        assert _is_authorized(user_id=123, chat_type="group", chat_id=-1001234567890) == (True, {123})
    finally:
        reset_settings_provider(token)


def test_callback_auth_treats_string_false_inbound_as_disabled() -> None:
    token = bind_settings_provider(
        lambda: SimpleNamespace(
            TG_BOT_INBOUND_ENABLED="false",
            TG_BOT_ALLOWED_USER_IDS=[123],
            TG_BOT_ALLOWED_CHAT_IDS="",
        )
    )
    try:
        assert _is_authorized(user_id=123, chat_type="private", chat_id=123) == (False, set())
    finally:
        reset_settings_provider(token)


def test_configured_invalid_group_chat_allowlist_fails_closed() -> None:
    token = bind_settings_provider(
        lambda: SimpleNamespace(
            TG_BOT_INBOUND_ENABLED=True,
            TG_BOT_ALLOWED_USER_IDS=[123],
            TG_BOT_ALLOWED_CHAT_IDS="not-a-chat-id",
        )
    )
    try:
        assert _is_authorized(user_id=123, chat_type="group", chat_id=-1001234567890) == (False, {123})
    finally:
        reset_settings_provider(token)


def test_settings_invalid_group_chat_allowlist_fails_closed() -> None:
    settings = Settings(_env_file=None, TG_BOT_INBOUND_ENABLED=True, TG_BOT_ALLOWED_USER_IDS="123", TG_BOT_ALLOWED_CHAT_IDS="not-a-chat-id")  # type: ignore[call-arg]
    token = bind_settings_provider(lambda: settings)
    try:
        assert settings.TG_BOT_ALLOWED_CHAT_IDS == [0]
        assert _is_authorized(user_id=123, chat_type="group", chat_id=-1001234567890) == (False, {123})
    finally:
        reset_settings_provider(token)


def test_settings_tuple_string_group_chat_allowlist_fails_closed() -> None:
    settings = Settings(
        _env_file=None,
        TG_BOT_INBOUND_ENABLED=True,
        TG_BOT_ALLOWED_USER_IDS="123",
        TG_BOT_ALLOWED_CHAT_IDS="()",
    )  # type: ignore[call-arg]
    token = bind_settings_provider(lambda: settings)
    try:
        assert settings.TG_BOT_ALLOWED_CHAT_IDS == [0]
        assert _is_authorized(user_id=123, chat_type="group", chat_id=-1001234567890) == (False, {123})
    finally:
        reset_settings_provider(token)
