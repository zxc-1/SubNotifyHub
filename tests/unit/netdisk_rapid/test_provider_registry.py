import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.provider_registry import (
    dynamic_openlist_provider_specs,
    provider_for_host,
    require_dynamic_openlist_provider,
)


@pytest.mark.parametrize(
    ("host", "provider"),
    [
        ("pan.quark.cn", "quark_share"),
        ("sub.pan.quark.cn", "quark_share"),
        ("drive.uc.cn", "uc_share"),
        ("pan.baidu.com", "baidu_share"),
        ("123pan.com", "123_share"),
        ("cloud.189.cn", "189_share"),
        ("pan.xunlei.com", "thunder_share"),
        ("mypikpak.com", "pikpak_share"),
        ("115.com", "115_share"),
        ("115cdn.com", "115_share"),
    ],
)
def test_provider_for_host_uses_one_fixed_registry(host: str, provider: str) -> None:
    assert provider_for_host(host) == provider


def test_dynamic_provider_specs_exclude_115() -> None:
    assert [item.name for item in dynamic_openlist_provider_specs()] == [
        "quark_share",
        "uc_share",
        "baidu_share",
        "123_share",
        "189_share",
        "thunder_share",
        "pikpak_share",
    ]


def test_require_dynamic_provider_rejects_115_and_unknown_values() -> None:
    for provider in ("115_share", "forged_provider"):
        with pytest.raises(NetdiskRapidError) as exc:
            require_dynamic_openlist_provider(provider)
        assert exc.value.code == "SOURCE_UNSUPPORTED_PROVIDER"
