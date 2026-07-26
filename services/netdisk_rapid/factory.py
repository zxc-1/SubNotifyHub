from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class NetdiskRapidRuntimeConfig:
    enabled: bool
    openlist_base_url: str | None
    openlist_token: str | None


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
    )
    return config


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
