"""Managed background services."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .base import Service as Service
    from .cloud115_health import Cloud115HealthService as Cloud115HealthService
    from .dashboard_health import DashboardHealthService as DashboardHealthService
    from .dashboard_health import run_once as run_dashboard_health_once
    from .hdhive_checkin import HDHiveCheckinService as HDHiveCheckinService
    from .hotlist import HotlistService as HotlistService
    from .manager import ServiceManager as ServiceManager
    from .poster_cache_evict import PosterCacheEvictService as PosterCacheEvictService

__all__ = [
    "Service",
    "ServiceManager",
    "PosterCacheEvictService",
    "HotlistService",
    "Cloud115HealthService",
    "DashboardHealthService",
    "run_dashboard_health_once",
    "HDHiveCheckinService",
]

_EXPORT_TARGETS = {
    "Service": (".base", "Service"),
    "ServiceManager": (".manager", "ServiceManager"),
    "PosterCacheEvictService": (".poster_cache_evict", "PosterCacheEvictService"),
    "HotlistService": (".hotlist", "HotlistService"),
    "Cloud115HealthService": (".cloud115_health", "Cloud115HealthService"),
    "DashboardHealthService": (".dashboard_health", "DashboardHealthService"),
    "run_dashboard_health_once": (".dashboard_health", "run_once"),
    "HDHiveCheckinService": (".hdhive_checkin", "HDHiveCheckinService"),
}


def __getattr__(name: str):
    target = _EXPORT_TARGETS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    return getattr(import_module(module_name, __name__), attr_name)


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
