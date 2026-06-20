from __future__ import annotations

from settings.all import Settings


def test_dynamic_openlist_providers_accept_json_array_string() -> None:
    settings = Settings(
        _env_file=None,
        NETDISK_RAPID_DYNAMIC_OPENLIST_PROVIDERS='["quark_share", "uc_share", "quark_share", ""]',
    )

    assert settings.NETDISK_RAPID_DYNAMIC_OPENLIST_PROVIDERS == ["quark_share", "uc_share"]
