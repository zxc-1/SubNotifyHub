"""Managed background services."""

from __future__ import annotations

from importlib import import_module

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
