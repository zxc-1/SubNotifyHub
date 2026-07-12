from __future__ import annotations

from dataclasses import fields
from types import SimpleNamespace

from services.netdisk_rapid.factory import NetdiskRapidRuntimeConfig, build_runtime_config, build_upload_policy
from services.netdisk_rapid.upload_fallback import UploadFallbackPolicy
from settings.all import Settings


def test_settings_expose_enabled_rapid_defaults() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    assert settings.NETDISK_RAPID_ENABLED is True
    assert settings.NETDISK_RAPID_OPENLIST_BASE_URL is None
    assert settings.NETDISK_RAPID_OPENLIST_TOKEN is None
    assert settings.NETDISK_RAPID_ALLOW_HYBRID_HASH is False
    assert settings.NETDISK_RAPID_HYBRID_MAX_BYTES == 0
    assert settings.NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED is False
    assert settings.NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES == 0
    assert settings.NETDISK_RAPID_DYNAMIC_OPENLIST_PROVIDERS == []


def test_build_runtime_config_allows_default_enabled_without_openlist_credentials() -> None:
    config = build_runtime_config(SimpleNamespace())

    assert isinstance(config, NetdiskRapidRuntimeConfig)
    assert config.enabled is True
    assert config.openlist_base_url is None
    assert config.openlist_token is None
    assert config.allow_hybrid_hash is False
    assert config.hybrid_max_bytes == 0
    assert {item.name for item in fields(NetdiskRapidRuntimeConfig)} == {
        "enabled",
        "openlist_base_url",
        "openlist_token",
        "allow_hybrid_hash",
        "hybrid_max_bytes",
        "upload_fallback_enabled",
        "upload_fallback_max_bytes",
    }


def test_runtime_config_has_no_dynamic_provider_setting() -> None:
    assert {item.name for item in fields(NetdiskRapidRuntimeConfig)} == {
        "enabled",
        "openlist_base_url",
        "openlist_token",
        "allow_hybrid_hash",
        "hybrid_max_bytes",
        "upload_fallback_enabled",
        "upload_fallback_max_bytes",
    }


def test_build_runtime_config_treats_string_false_enabled_as_disabled() -> None:
    config = build_runtime_config(SimpleNamespace(NETDISK_RAPID_ENABLED="false"))

    assert config.enabled is False


def test_build_runtime_config_treats_string_false_upload_fallback_as_disabled() -> None:
    config = build_runtime_config(SimpleNamespace(NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED="false"))

    assert config.upload_fallback_enabled is False


def test_build_runtime_config_treats_string_false_hybrid_hash_as_disabled() -> None:
    config = build_runtime_config(SimpleNamespace(NETDISK_RAPID_ALLOW_HYBRID_HASH="false"))

    assert config.allow_hybrid_hash is False


def test_build_runtime_config_treats_common_false_strings_as_disabled() -> None:
    config = build_runtime_config(
        SimpleNamespace(
            NETDISK_RAPID_ENABLED="0",
            NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED="no",
            NETDISK_RAPID_ALLOW_HYBRID_HASH="off",
        )
    )

    assert config.enabled is False
    assert config.upload_fallback_enabled is False
    assert config.allow_hybrid_hash is False


def test_build_runtime_config_treats_unknown_default_disabled_bool_strings_as_disabled() -> None:
    config = build_runtime_config(
        SimpleNamespace(
            NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED="maybe",
            NETDISK_RAPID_ALLOW_HYBRID_HASH="maybe",
        )
    )

    assert config.upload_fallback_enabled is False
    assert config.allow_hybrid_hash is False


def test_build_runtime_config_treats_unknown_enabled_bool_string_as_disabled() -> None:
    config = build_runtime_config(SimpleNamespace(NETDISK_RAPID_ENABLED="maybe"))

    assert config.enabled is False


def test_build_runtime_config_treats_nonnumeric_hybrid_max_bytes_as_zero() -> None:
    config = build_runtime_config(SimpleNamespace(NETDISK_RAPID_HYBRID_MAX_BYTES="abc"))

    assert config.hybrid_max_bytes == 0


def test_build_runtime_config_treats_nonnumeric_upload_fallback_max_bytes_as_zero() -> None:
    config = build_runtime_config(SimpleNamespace(NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES="abc"))

    assert config.upload_fallback_max_bytes == 0


def test_build_runtime_config_treats_boolean_byte_limits_as_zero() -> None:
    config = build_runtime_config(
        SimpleNamespace(
            NETDISK_RAPID_HYBRID_MAX_BYTES=True,
            NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES=True,
        )
    )

    assert config.hybrid_max_bytes == 0
    assert config.upload_fallback_max_bytes == 0


def test_build_runtime_config_keeps_openlist_missing_as_runtime_transport_state() -> None:
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="",
        NETDISK_RAPID_OPENLIST_TOKEN="",
    )

    config = build_runtime_config(settings)

    assert config.enabled is True
    assert config.openlist_base_url is None
    assert config.openlist_token is None


def test_build_runtime_config_ignores_boolean_openlist_text_settings() -> None:
    settings = SimpleNamespace(
        NETDISK_RAPID_OPENLIST_BASE_URL=True,
        NETDISK_RAPID_OPENLIST_TOKEN=True,
    )

    config = build_runtime_config(settings)

    assert config.openlist_base_url is None
    assert config.openlist_token is None


def test_build_runtime_config_normalizes_openlist_url() -> None:
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="https://openlist.example.test/",
        NETDISK_RAPID_OPENLIST_TOKEN="token",
        NETDISK_RAPID_ALLOW_HYBRID_HASH=True,
        NETDISK_RAPID_HYBRID_MAX_BYTES=1024,
        NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED=True,
        NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES=2048,
    )

    config = build_runtime_config(settings)

    assert config.enabled is True
    assert config.openlist_base_url == "https://openlist.example.test"
    assert config.openlist_token == "token"
    assert config.allow_hybrid_hash is True
    assert config.hybrid_max_bytes == 1024
    assert config.upload_fallback_enabled is True
    assert config.upload_fallback_max_bytes == 2048


def test_hybrid_default_stays_zero_to_avoid_surprise_full_reads() -> None:
    config = build_runtime_config(SimpleNamespace())

    assert config.allow_hybrid_hash is False
    assert config.hybrid_max_bytes == 0


def test_build_upload_policy_from_runtime_config() -> None:
    config = NetdiskRapidRuntimeConfig(
        enabled=True,
        openlist_base_url="https://openlist.example.test",
        openlist_token="token",
        allow_hybrid_hash=False,
        hybrid_max_bytes=0,
        upload_fallback_enabled=True,
        upload_fallback_max_bytes=4096,
    )

    policy = build_upload_policy(config)

    assert isinstance(policy, UploadFallbackPolicy)
    assert policy.enabled is True
    assert policy.max_bytes == 4096
