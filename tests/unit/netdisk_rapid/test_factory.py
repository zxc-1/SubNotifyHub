from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.factory import NetdiskRapidRuntimeConfig, build_runtime_config, build_upload_policy
from services.netdisk_rapid.upload_fallback import UploadFallbackPolicy
from settings.all import Settings


def test_settings_expose_disabled_rapid_defaults() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    assert settings.NETDISK_RAPID_ENABLED is False
    assert settings.NETDISK_RAPID_OPENLIST_BASE_URL is None
    assert settings.NETDISK_RAPID_OPENLIST_TOKEN is None
    assert settings.NETDISK_RAPID_ALLOW_HYBRID_HASH is False
    assert settings.NETDISK_RAPID_HYBRID_MAX_BYTES == 0
    assert settings.NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED is False
    assert settings.NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES == 0
    assert settings.NETDISK_RAPID_DYNAMIC_OPENLIST_PROVIDERS == []


def test_build_runtime_config_allows_disabled_without_openlist_credentials() -> None:
    config = build_runtime_config(SimpleNamespace(NETDISK_RAPID_ENABLED=False))

    assert isinstance(config, NetdiskRapidRuntimeConfig)
    assert config.enabled is False
    assert config.openlist_base_url is None
    assert config.openlist_token is None
    assert config.allow_hybrid_hash is False
    assert config.hybrid_max_bytes == 0
    assert config.dynamic_openlist_providers == frozenset()


def test_build_runtime_config_requires_openlist_base_url_and_token_when_enabled() -> None:
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="",
        NETDISK_RAPID_OPENLIST_TOKEN="",
    )

    with pytest.raises(NetdiskRapidError) as exc_info:
        build_runtime_config(settings)

    assert exc_info.value.code == "TARGET_TRANSPORT_NOT_CONFIGURED"
    assert "NETDISK_RAPID_OPENLIST_BASE_URL" in exc_info.value.message
    assert "NETDISK_RAPID_OPENLIST_TOKEN" in exc_info.value.message


def test_build_runtime_config_normalizes_openlist_url_and_dynamic_providers() -> None:
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        NETDISK_RAPID_OPENLIST_BASE_URL="https://openlist.example.test/",
        NETDISK_RAPID_OPENLIST_TOKEN="token",
        NETDISK_RAPID_ALLOW_HYBRID_HASH=True,
        NETDISK_RAPID_HYBRID_MAX_BYTES=1024,
        NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED=True,
        NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES=2048,
        NETDISK_RAPID_DYNAMIC_OPENLIST_PROVIDERS=["quark_share", "", "quark_share", "uc_share"],
    )

    config = build_runtime_config(settings)

    assert config.enabled is True
    assert config.openlist_base_url == "https://openlist.example.test"
    assert config.openlist_token == "token"
    assert config.allow_hybrid_hash is True
    assert config.hybrid_max_bytes == 1024
    assert config.upload_fallback_enabled is True
    assert config.upload_fallback_max_bytes == 2048
    assert config.dynamic_openlist_providers == frozenset({"quark_share", "uc_share"})


def test_build_upload_policy_from_runtime_config() -> None:
    config = NetdiskRapidRuntimeConfig(
        enabled=True,
        openlist_base_url="https://openlist.example.test",
        openlist_token="token",
        allow_hybrid_hash=False,
        hybrid_max_bytes=0,
        upload_fallback_enabled=True,
        upload_fallback_max_bytes=4096,
        dynamic_openlist_providers=frozenset({"quark_share"}),
    )

    policy = build_upload_policy(config)

    assert isinstance(policy, UploadFallbackPolicy)
    assert policy.enabled is True
    assert policy.max_bytes == 4096
