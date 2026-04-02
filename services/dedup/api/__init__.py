# -*- coding: utf-8 -*-
"""Dedup API routes module.

This module provides all API endpoints for the dedup feature.
Routes are organized by functional domain for better maintainability.

Usage:
    from services.dedup.api import router
    app.include_router(router, prefix="/api/dedup")
"""

from __future__ import annotations

from importlib import import_module

from fastapi import APIRouter

__all__ = [
    "router",
    "_success_response",
    "_error_response",
    "logger",
    "log_fetch",
    "get_admin_user",
]

_BASE_EXPORTS = {
    "_success_response",
    "_error_response",
    "logger",
    "log_fetch",
    "get_admin_user",
}

_ROUTE_MODULES = [
    ".scan",
    ".groups",
    ".clean",
    ".monitor",
    ".config",
    ".whitelist",
    ".operations",
    ".pending",
    ".schedule",
    ".templates",
    ".notify",
    ".history",
    ".batch",
    ".files",
    ".export",
    ".sources",
]


def _base_module():
    return import_module(".base", __name__)


def _route_module(module_name: str):
    return import_module(module_name, __name__)


def _build_router() -> APIRouter:
    combined_router = APIRouter(prefix="/api/dedup", tags=["dedup"])
    for module_name in _ROUTE_MODULES:
        combined_router.include_router(_route_module(module_name).router)
    return combined_router


router = _build_router()


def __getattr__(name: str):
    if name in _BASE_EXPORTS:
        return getattr(_base_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
