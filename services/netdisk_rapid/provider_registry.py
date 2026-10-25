from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from services.netdisk_rapid.errors import NetdiskRapidError

# stock 分享判定类别（文档 1 方案 A + 文档 2 阿里叠加）：
# - account：靠账号存储凭证读分享（夸克/UC，list_storages 查账号驱动）。
# - share_driver：靠 stock 分享驱动直接挂分享链接（123/PikPak，无需账号）。
# - account_backed_share_driver：源用 stock 分享驱动，但挂载需注入账号存储凭证。
# - unsupported：当前 OpenList 无对应分享驱动。
StockShareKind = Literal["account", "share_driver", "account_backed_share_driver", "unsupported"]


@dataclass(frozen=True, slots=True)
class ShareProviderSpec:
    name: str
    display_name: str
    hosts: tuple[str, ...]
    supports_dynamic_openlist: bool
    # 以下均为后端内部字段，不进任何 API 视图（零对外契约变更）。
    openlist_account_driver: str | None = None  # list_storages 返回的 driver（官方 Config.Name）
    stock_share_kind: StockShareKind = "unsupported"
    unsupported_reason: str | None = None  # stock_share_kind == "unsupported" 时的可操作原因


SUPPORTED_SHARE_PROVIDERS: tuple[ShareProviderSpec, ...] = (
    ShareProviderSpec("quark_share", "夸克", ("pan.quark.cn",), True, openlist_account_driver="Quark", stock_share_kind="account"),
    ShareProviderSpec("uc_share", "UC", ("drive.uc.cn",), True, openlist_account_driver="UC", stock_share_kind="account"),
    ShareProviderSpec("baidu_share", "百度", ("pan.baidu.com",), True, "BaiduNetdisk", "account_backed_share_driver"),
    ShareProviderSpec("123_share", "123云盘", ("123pan.com", "123pan.cn"), True, openlist_account_driver="123Pan", stock_share_kind="share_driver"),
    ShareProviderSpec("189_share", "天翼云盘", ("cloud.189.cn",), True, "189CloudPC", "account_backed_share_driver"),
    ShareProviderSpec("thunder_share", "迅雷", ("pan.xunlei.com",), True, "ThunderBrowser", "account_backed_share_driver"),
    ShareProviderSpec("pikpak_share", "PikPak", ("mypikpak.com",), True, openlist_account_driver="PikPak", stock_share_kind="share_driver"),
    ShareProviderSpec(
        "aliyun_share",
        "阿里云盘",
        ("alipan.com", "aliyundrive.com"),
        True,
        openlist_account_driver="AliyundriveOpen",
        stock_share_kind="account_backed_share_driver",
    ),
    ShareProviderSpec("guangya_share", "光鸭网盘", ("guangyapan.com",), True, "GuangYaPan", "account_backed_share_driver"),
)

_BY_NAME = {item.name: item for item in SUPPORTED_SHARE_PROVIDERS}

_CONNECTION_PROVIDER_IDS: dict[str, str] = {
    "quark_share": "quark",
    "uc_share": "uc",
    "aliyun_share": "aliyun",
    "123_share": "pan123",
    "pikpak_share": "pikpak",
    "baidu_share": "baidu",
    "189_share": "cloud189",
    "thunder_share": "thunder",
    "guangya_share": "guangya",
}
_STABLE_CONNECTION_PROVIDER_IDS = frozenset({*_CONNECTION_PROVIDER_IDS.values(), "pan115", "openlist_legacy"})
_SHARE_PROVIDER_IDS = {connection: source for source, connection in _CONNECTION_PROVIDER_IDS.items()}


def connection_provider_id(source_provider: str) -> str:
    """Map a persisted Rapid provider ID to the connection catalog ID."""

    normalized = str(source_provider or "").strip()
    mapped = _CONNECTION_PROVIDER_IDS.get(normalized)
    if mapped is not None:
        return mapped
    if normalized in _STABLE_CONNECTION_PROVIDER_IDS:
        return normalized
    raise NetdiskRapidError("SOURCE_UNSUPPORTED_PROVIDER", f"unsupported share provider: {normalized}")


def share_provider_id(provider_id: str) -> str:
    normalized = connection_provider_id(provider_id)
    try:
        return _SHARE_PROVIDER_IDS[normalized]
    except KeyError:
        raise NetdiskRapidError("SOURCE_UNSUPPORTED_PROVIDER", f"unsupported share provider: {normalized}") from None


def provider_for_host(host: str) -> str:
    normalized = str(host or "").strip().rstrip(".").lower()
    for spec in SUPPORTED_SHARE_PROVIDERS:
        if any(normalized == candidate or normalized.endswith(f".{candidate}") for candidate in spec.hosts):
            return spec.name
    raise NetdiskRapidError("SOURCE_UNSUPPORTED_PROVIDER", f"unsupported share URL: {normalized}")


def require_supported_provider(provider: str) -> ShareProviderSpec:
    normalized = str(provider or "").strip()
    spec = _BY_NAME.get(normalized)
    if spec is None:
        raise NetdiskRapidError("SOURCE_UNSUPPORTED_PROVIDER", f"unsupported share provider: {normalized}")
    return spec


def require_dynamic_openlist_provider(provider: str) -> ShareProviderSpec:
    spec = require_supported_provider(provider)
    if not spec.supports_dynamic_openlist:
        raise NetdiskRapidError(
            "SOURCE_UNSUPPORTED_PROVIDER",
            f"provider does not support dynamic OpenList fallback: {spec.name}",
        )
    return spec


def dynamic_openlist_provider_specs() -> tuple[ShareProviderSpec, ...]:
    return tuple(item for item in SUPPORTED_SHARE_PROVIDERS if item.supports_dynamic_openlist)
