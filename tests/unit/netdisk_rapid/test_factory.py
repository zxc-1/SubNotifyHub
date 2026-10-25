from __future__ import annotations

from dataclasses import fields
from types import SimpleNamespace

import pytest

from services.netdisk_rapid.factory import NetdiskRapidRuntimeConfig, build_runtime_config
from settings.all import Settings


def test_settings_expose_enabled_rapid_defaults_without_legacy_transport() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.NETDISK_RAPID_ENABLED is True
    assert not hasattr(settings, "NETDISK_RAPID_OPENLIST_BASE_URL")
    assert not hasattr(settings, "NETDISK_RAPID_OPENLIST_TOKEN")


def test_runtime_config_contains_only_enabled_state() -> None:
    config = build_runtime_config(SimpleNamespace())
    assert isinstance(config, NetdiskRapidRuntimeConfig)
    assert config.enabled is True
    assert {item.name for item in fields(NetdiskRapidRuntimeConfig)} == {"enabled"}
    assert not hasattr(config, "openlist_base_url")
    assert not hasattr(config, "openlist_token")


@pytest.mark.parametrize("value,expected", [("false", False), ("0", False), ("maybe", False), (True, True), ("true", True), (None, True)])
def test_build_runtime_config_parses_enabled_flag(value, expected: bool) -> None:
    assert build_runtime_config(SimpleNamespace(NETDISK_RAPID_ENABLED=value)).enabled is expected


@pytest.mark.parametrize("retired", [None, "", True, "https://openlist.example.test/", "stored-secret"])
def test_build_runtime_config_ignores_retired_url_and_token(retired) -> None:
    config = build_runtime_config(SimpleNamespace(NETDISK_RAPID_ENABLED=True, NETDISK_RAPID_OPENLIST_BASE_URL=retired, NETDISK_RAPID_OPENLIST_TOKEN=retired))
    assert config == NetdiskRapidRuntimeConfig(enabled=True)
    assert not hasattr(config, "openlist_base_url")
    assert not hasattr(config, "openlist_token")


def test_build_runtime_config_never_reads_retired_settings() -> None:
    class SettingsWithoutOpenList:
        NETDISK_RAPID_ENABLED = True

        def __getattribute__(self, key):
            if "OPENLIST" in key:
                raise AssertionError(f"retired setting was read: {key}")
            return super().__getattribute__(key)

    assert build_runtime_config(SettingsWithoutOpenList()).enabled is True
