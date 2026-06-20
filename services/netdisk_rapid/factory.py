from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from services.netdisk_rapid.upload_fallback import UploadFallbackPolicy


@dataclass(frozen=True)
class NetdiskRapidRuntimeConfig:
    enabled: bool
    openlist_base_url: str | None
    openlist_token: str | None
    allow_hybrid_hash: bool
    hybrid_max_bytes: int
    upload_fallback_enabled: bool
    upload_fallback_max_bytes: int
    dynamic_openlist_providers: frozenset[str]


def build_runtime_config(settings: Any) -> NetdiskRapidRuntimeConfig:
    enabled = _option_bool(getattr(settings, "NETDISK_RAPID_ENABLED", True), default=True)
    openlist_base_url = _optional_text(getattr(settings, "NETDISK_RAPID_OPENLIST_BASE_URL", None))
    if openlist_base_url is not None:
        openlist_base_url = openlist_base_url.rstrip("/")
    openlist_token = _optional_text(getattr(settings, "NETDISK_RAPID_OPENLIST_TOKEN", None))

    config = NetdiskRapidRuntimeConfig(
        enabled=enabled,
        openlist_base_url=openlist_base_url,
        openlist_token=openlist_token,
        allow_hybrid_hash=_option_bool(getattr(settings, "NETDISK_RAPID_ALLOW_HYBRID_HASH", False), default=False),
        hybrid_max_bytes=_non_negative_int(getattr(settings, "NETDISK_RAPID_HYBRID_MAX_BYTES", 0)),
        upload_fallback_enabled=_option_bool(getattr(settings, "NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED", False), default=False),
        upload_fallback_max_bytes=_non_negative_int(getattr(settings, "NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES", 0)),
        dynamic_openlist_providers=frozenset(_iter_provider_names(getattr(settings, "NETDISK_RAPID_DYNAMIC_OPENLIST_PROVIDERS", []))),
    )
    return config


def build_upload_policy(config: NetdiskRapidRuntimeConfig) -> UploadFallbackPolicy:
    return UploadFallbackPolicy(enabled=config.upload_fallback_enabled, max_bytes=config.upload_fallback_max_bytes)


def _optional_text(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    text = str(value or "").strip()
    return text or None


def _option_bool(value: object, *, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if not text:
            return default
        if text in {"0", "false", "no", "off"}:
            return False
        if text in {"1", "true", "yes", "on"}:
            return True
        return False
    return bool(value)


def _non_negative_int(value: object) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _iter_provider_names(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        raw_items: list[object] = list(value.replace("\n", ",").replace(";", ",").split(","))
    elif isinstance(value, (list, tuple, set, frozenset)):
        raw_items = list(value)
    else:
        raw_items = [value]

    providers: list[str] = []
    for item in raw_items:
        if isinstance(item, bool):
            continue
        provider = str(item or "").strip()
        if provider and provider not in providers:
            providers.append(provider)
    return tuple(providers)
