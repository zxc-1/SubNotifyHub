"""Project-local page access subsystem."""

from __future__ import annotations

from importlib import import_module
from typing import Any

__all__ = [
    "AccessPolicy",
    "AssetRequest",
    "AssetService",
    "AssetSnapshot",
    "GatewayService",
    "PageGateway",
    "PageRequest",
    "PageSnapshot",
    "asset_service",
    "get_or_create_asset_service",
    "get_or_create_page_service",
    "page_service",
]

_EXPORTS = {
    "AccessPolicy": ("web_access.models", "AccessPolicy"),
    "AssetRequest": ("web_access.models", "AssetRequest"),
    "AssetService": ("web_access.asset_service", "AssetService"),
    "AssetSnapshot": ("web_access.models", "AssetSnapshot"),
    "GatewayService": ("web_access.service", "GatewayService"),
    "PageGateway": ("web_access.gateway", "PageGateway"),
    "PageRequest": ("web_access.models", "PageRequest"),
    "PageSnapshot": ("web_access.models", "PageSnapshot"),
    "asset_service": ("web_access.service", "asset_service"),
    "get_or_create_asset_service": ("web_access.asset_service", "get_or_create_asset_service"),
    "get_or_create_page_service": ("web_access.service", "get_or_create_page_service"),
    "page_service": ("web_access.service", "page_service"),
}


def __getattr__(name: str) -> Any:
    try:
        module_name, attr_name = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(name) from exc
    module = import_module(module_name)
    value = getattr(module, attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
