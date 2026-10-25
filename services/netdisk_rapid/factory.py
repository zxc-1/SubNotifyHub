from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class NetdiskRapidRuntimeConfig:
    enabled: bool


def build_runtime_config(settings: Any) -> NetdiskRapidRuntimeConfig:
    enabled = _option_bool(getattr(settings, "NETDISK_RAPID_ENABLED", True), default=True)
    config = NetdiskRapidRuntimeConfig(
        enabled=enabled,
    )
    return config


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
