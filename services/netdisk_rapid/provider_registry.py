from __future__ import annotations

from dataclasses import dataclass

from services.netdisk_rapid.errors import NetdiskRapidError


@dataclass(frozen=True, slots=True)
class ShareProviderSpec:
    name: str
    display_name: str
    hosts: tuple[str, ...]
    supports_dynamic_openlist: bool


SUPPORTED_SHARE_PROVIDERS: tuple[ShareProviderSpec, ...] = (
    ShareProviderSpec("115_share", "115", ("115.com", "115cdn.com"), False),
    ShareProviderSpec("quark_share", "夸克", ("pan.quark.cn",), True),
    ShareProviderSpec("uc_share", "UC", ("drive.uc.cn",), True),
    ShareProviderSpec("baidu_share", "百度", ("pan.baidu.com",), True),
    ShareProviderSpec("123_share", "123云盘", ("123pan.com",), True),
    ShareProviderSpec("189_share", "天翼云盘", ("cloud.189.cn",), True),
    ShareProviderSpec("thunder_share", "迅雷", ("pan.xunlei.com",), True),
    ShareProviderSpec("pikpak_share", "PikPak", ("mypikpak.com",), True),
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
