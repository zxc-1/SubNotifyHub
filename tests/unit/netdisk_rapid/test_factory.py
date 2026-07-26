from __future__ import annotations

from dataclasses import fields
from types import SimpleNamespace

from services.netdisk_rapid.factory import NetdiskRapidRuntimeConfig, build_runtime_config
from settings.all import Settings


def test_settings_expose_enabled_rapid_defaults() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    assert settings.NETDISK_RAPID_ENABLED is True
    assert settings.NETDISK_RAPID_OPENLIST_BASE_URL is None
    assert settings.NETDISK_RAPID_OPENLIST_TOKEN is None


def test_runtime_config_contains_only_runtime_connection_fields() -> None:
    config = build_runtime_config(SimpleNamespace())

    assert isinstance(config, NetdiskRapidRuntimeConfig)
    assert config.enabled is True
    assert config.openlist_base_url is None
    assert config.openlist_token is None
    assert {item.name for item in fields(NetdiskRapidRuntimeConfig)} == {
        "enabled",
        "openlist_base_url",
        "openlist_token",
    }


def test_build_runtime_config_parses_enabled_flag() -> None:
    assert build_runtime_config(SimpleNamespace(NETDISK_RAPID_ENABLED="false")).enabled is False
    assert build_runtime_config(SimpleNamespace(NETDISK_RAPID_ENABLED="0")).enabled is False
    assert build_runtime_config(SimpleNamespace(NETDISK_RAPID_ENABLED="maybe")).enabled is False


def test_build_runtime_config_keeps_missing_openlist_as_runtime_transport_state() -> None:
    config = build_runtime_config(
        SimpleNamespace(
            NETDISK_RAPID_ENABLED=True,
            NETDISK_RAPID_OPENLIST_BASE_URL="",
            NETDISK_RAPID_OPENLIST_TOKEN="",
        )
    )

    assert config.enabled is True
    assert config.openlist_base_url is None
    assert config.openlist_token is None


def test_build_runtime_config_ignores_boolean_openlist_text_settings() -> None:
    config = build_runtime_config(
        SimpleNamespace(
            NETDISK_RAPID_OPENLIST_BASE_URL=True,
            NETDISK_RAPID_OPENLIST_TOKEN=True,
        )
    )

    assert config.openlist_base_url is None
    assert config.openlist_token is None


def test_build_runtime_config_normalizes_openlist_url() -> None:
    config = build_runtime_config(
        SimpleNamespace(
            NETDISK_RAPID_ENABLED=True,
            NETDISK_RAPID_OPENLIST_BASE_URL="https://openlist.example.test/",
            NETDISK_RAPID_OPENLIST_TOKEN="token",
        )
    )

    assert config.enabled is True
    assert config.openlist_base_url == "https://openlist.example.test"
    assert config.openlist_token == "token"
