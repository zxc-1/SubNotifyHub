import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.provider_registry import (
    dynamic_openlist_provider_specs,
    provider_for_host,
    require_dynamic_openlist_provider,
    require_supported_provider,
)

EXPECTED_PROVIDERS = [
    "quark_share",
    "uc_share",
    "baidu_share",
    "123_share",
    "189_share",
    "thunder_share",
    "pikpak_share",
    "aliyun_share",
    "guangya_share",
]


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
    ],
)
def test_provider_for_host_uses_one_fixed_registry(host: str, provider: str) -> None:
    assert provider_for_host(host) == provider


def test_dynamic_provider_specs_are_the_fixed_nine_provider_contract() -> None:
    assert [item.name for item in dynamic_openlist_provider_specs()] == EXPECTED_PROVIDERS


@pytest.mark.parametrize("host", ["guangyapan.com", "www.guangyapan.com", "share.guangyapan.com"])
def test_guangya_hosts_use_one_fixed_provider(host: str) -> None:
    assert provider_for_host(host) == "guangya_share"


@pytest.mark.parametrize(
    "host",
    ["www.alipan.com", "alipan.com", "www.aliyundrive.com", "aliyundrive.com"],
)
def test_provider_for_host_maps_aliyun_share(host: str) -> None:
    assert provider_for_host(host) == "aliyun_share"


def test_aliyun_share_is_account_backed_share_driver() -> None:
    # 阿里：源用 AliyundriveShare 分享驱动，但挂载需 AliyundriveOpen 账号的 refresh_token → 账号型判定。
    spec = require_supported_provider("aliyun_share")
    assert spec.openlist_account_driver == "AliyundriveOpen"
    assert spec.stock_share_kind == "account_backed_share_driver"
    assert spec.unsupported_reason is None


def test_powerlist_account_backed_provider_driver_contract() -> None:
    expected = {
        "baidu_share": ("BaiduNetdisk", "account_backed_share_driver"),
        "189_share": ("189CloudPC", "account_backed_share_driver"),
        "thunder_share": ("ThunderBrowser", "account_backed_share_driver"),
        "guangya_share": ("GuangYaPan", "account_backed_share_driver"),
    }
    actual = {
        name: (
            require_supported_provider(name).openlist_account_driver,
            require_supported_provider(name).stock_share_kind,
        )
        for name in expected
    }
    assert actual == expected


@pytest.mark.parametrize("host", ["115.com", "115cdn.com"])
def test_rapid_provider_registry_rejects_115_hosts(host: str) -> None:
    with pytest.raises(NetdiskRapidError) as exc:
        provider_for_host(host)

    assert exc.value.code == "SOURCE_UNSUPPORTED_PROVIDER"


def test_require_dynamic_provider_rejects_115_and_unknown_values() -> None:
    for provider in ("115_share", "forged_provider"):
        with pytest.raises(NetdiskRapidError) as exc:
            require_dynamic_openlist_provider(provider)
        assert exc.value.code == "SOURCE_UNSUPPORTED_PROVIDER"


# 判定语义重构（文档 1 方案 A）：ShareProviderSpec 需带账号驱动名与 stock 分享判定类别。
@pytest.mark.parametrize(
    ("provider", "account_driver", "kind"),
    [
        ("quark_share", "Quark", "account"),
        ("uc_share", "UC", "account"),
        ("baidu_share", "BaiduNetdisk", "account_backed_share_driver"),
        ("123_share", "123Pan", "share_driver"),
        ("189_share", "189CloudPC", "account_backed_share_driver"),
        ("thunder_share", "ThunderBrowser", "account_backed_share_driver"),
        ("pikpak_share", "PikPak", "share_driver"),
        ("guangya_share", "GuangYaPan", "account_backed_share_driver"),
    ],
)
def test_dynamic_provider_carries_account_driver_and_stock_share_kind(provider: str, account_driver: str, kind: str) -> None:
    spec = require_supported_provider(provider)
    assert spec.openlist_account_driver == account_driver
    assert spec.stock_share_kind == kind


def test_unsupported_providers_carry_reason_and_others_do_not() -> None:
    for spec in dynamic_openlist_provider_specs():
        if spec.stock_share_kind == "unsupported":
            assert spec.unsupported_reason, f"{spec.name} 缺少不支持原因"
        else:
            assert spec.unsupported_reason is None
