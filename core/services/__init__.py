"""Managed background services."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import core.services.base as _base
    import core.services.cloud115_health as _cloud115_health
    import core.services.dashboard_health as _dashboard_health
    import core.services.hdhive_checkin as _hdhive_checkin
    import core.services.hotlist as _hotlist
    import core.services.manager as _manager
    import core.services.poster_cache_evict as _poster_cache_evict

    Service = _base.Service
    ServiceManager = _manager.ServiceManager
    PosterCacheEvictService = _poster_cache_evict.PosterCacheEvictService
    HotlistService = _hotlist.HotlistService
    Cloud115HealthService = _cloud115_health.Cloud115HealthService
    DashboardHealthService = _dashboard_health.DashboardHealthService
    run_dashboard_health_once = _dashboard_health.run_once
    HDHiveCheckinService = _hdhive_checkin.HDHiveCheckinService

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
