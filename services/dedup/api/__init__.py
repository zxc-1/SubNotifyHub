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
from typing import TYPE_CHECKING
from typing import Any as _Any

from fastapi import APIRouter
from fastapi.routing import APIRoute
from starlette.routing import request_response

if TYPE_CHECKING:
    _success_response: _Any
    _error_response: _Any
    logger: _Any
    log_fetch: _Any
    get_admin_user: _Any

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
    # FastAPI ``include_router`` 内部用 ``route_class_override=type(route)`` 保留
    # 子路由原 class, 父 router 上设置的 ``route_class`` 不会传播。这里在合并完成
    # 后, 把每个 APIRoute 改挂到 ``DedupAPIRoute``, 让所有 handler 都被全局
    # try/except 兜底 (Batch 8 / M1)。
    from ._exceptions import DedupAPIRoute

    combined_router = APIRouter(prefix="/api/dedup", tags=["dedup"])
    for module_name in _ROUTE_MODULES:
        combined_router.include_router(_route_module(module_name).router)

    for route in combined_router.routes:
        if isinstance(route, APIRoute) and not isinstance(route, DedupAPIRoute):
            route.__class__ = DedupAPIRoute
            # ``self.app`` 在 APIRoute.__init__ 里就被定型 (绑定旧的 get_route_handler),
            # 改 __class__ 之后必须重建一次, 让新 class 的 get_route_handler 生效。
            route.app = request_response(route.get_route_handler())
    return combined_router


router = _build_router()


def __getattr__(name: str):
    if name in _BASE_EXPORTS:
        return getattr(_base_module(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
