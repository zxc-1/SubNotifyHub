from typing import Any

from .base import Service as Service
from .cloud115_health import Cloud115HealthService as Cloud115HealthService
from .dashboard_health import DashboardHealthService as DashboardHealthService
from .dashboard_health import run_once as run_dashboard_health_once
from .hdhive_checkin import HDHiveCheckinService as HDHiveCheckinService
from .hotlist import HotlistService as HotlistService
from .manager import ServiceManager as ServiceManager
from .poster_cache_evict import PosterCacheEvictService as PosterCacheEvictService

async def run_dashboard_health_once(app: Any) -> dict[str, Any]: ...
