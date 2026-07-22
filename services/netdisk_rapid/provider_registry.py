from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from services.netdisk_rapid.errors import NetdiskRapidError

# stock 分享判定类别（文档 1 方案 A + 文档 2 阿里叠加）：
# - account：靠账号存储凭证读分享（夸克/UC，list_storages 查账号驱动）。
# - share_driver：靠 stock 分享驱动直接挂分享链接（123/PikPak，无需账号）。
# - account_backed_share_driver：源用 stock 分享驱动，但挂载需注入账号存储凭证（阿里：
#   AliyundriveShare 需 AliyundriveOpen 的 refresh_token）→ 判定同账号型（需挂账号），
#   但可用还额外要求分享驱动已注册。
# - unsupported：此版 OpenList 无对应分享驱动，配账号也读不了（百度/天翼/迅雷）。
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
    ShareProviderSpec("115_share", "115", ("115.com", "115cdn.com"), False),
    ShareProviderSpec("quark_share", "夸克", ("pan.quark.cn",), True, openlist_account_driver="Quark", stock_share_kind="account"),
    ShareProviderSpec("uc_share", "UC", ("drive.uc.cn",), True, openlist_account_driver="UC", stock_share_kind="account"),
    ShareProviderSpec(
        "baidu_share",
        "百度",
        ("pan.baidu.com",),
        True,
        openlist_account_driver="BaiduNetdisk",
        stock_share_kind="unsupported",
        unsupported_reason="此版 OpenList 无 BaiduShare 分享驱动，无法秒传百度分享（配账号也无效）",
    ),
    ShareProviderSpec("123_share", "123云盘", ("123pan.com",), True, openlist_account_driver="123Pan", stock_share_kind="share_driver"),
    ShareProviderSpec(
        "189_share",
        "天翼云盘",
        ("cloud.189.cn",),
        True,
        openlist_account_driver="189CloudPC",
        stock_share_kind="unsupported",
        unsupported_reason="此版 OpenList 无 189Share 分享驱动，无法秒传天翼分享（配账号也无效）",
    ),
    ShareProviderSpec(
        "thunder_share",
        "迅雷",
        ("pan.xunlei.com",),
        True,
        openlist_account_driver="Thunder",
        stock_share_kind="unsupported",
        unsupported_reason="此版 OpenList 无 ThunderShare 分享驱动，无法秒传迅雷分享（配账号也无效）",
    ),
    ShareProviderSpec("pikpak_share", "PikPak", ("mypikpak.com",), True, openlist_account_driver="PikPak", stock_share_kind="share_driver"),
    ShareProviderSpec(
        "aliyun_share",
        "阿里云盘",
        ("alipan.com", "aliyundrive.com"),
        True,
        openlist_account_driver="AliyundriveOpen",
        stock_share_kind="account_backed_share_driver",
    ),
)

_BY_NAME = {item.name: item for item in SUPPORTED_SHARE_PROVIDERS}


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
