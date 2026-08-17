"""业务服务层

包含扫描、清理、入库监控等业务服务。
依赖 core、stores、integrations 层。
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING
from typing import Any as _Any

if TYPE_CHECKING:
    MediaScanner: _Any
    get_media_scanner: _Any
    reset_media_scanner: _Any
    Cleaner: _Any
    get_cleaner: _Any
    reset_cleaner: _Any
    IngestMonitor: _Any
    get_ingest_monitor: _Any
    LogActionResult: _Any
    BatchLogActionResult: _Any
    DedupNotifier: _Any
    NotifyConfig: _Any
    get_dedup_notifier: _Any
    DedupScheduler: _Any
    ScheduleConfig: _Any
    ScheduleStatus: _Any
    CronParser: _Any
    get_scheduler: _Any
    BatchOpsService: _Any
    BatchSelectCriteria: _Any
    BatchSelectResult: _Any
    BatchCleanRequest: _Any
    BatchCleanResult: _Any
    get_batch_ops_service: _Any
    FileOpsService: _Any
    FileDetail: _Any
    SetRecommendResult: _Any
    CleanFileResult: _Any
    get_file_ops_service: _Any
    IndexService: _Any
    get_index_service: _Any
    set_index_service: _Any

__all__ = [
    "MediaScanner",
    "get_media_scanner",
    "reset_media_scanner",
    "Cleaner",
    "get_cleaner",
    "reset_cleaner",
    "IngestMonitor",
    "get_ingest_monitor",
    "LogActionResult",
    "BatchLogActionResult",
    "DedupNotifier",
    "NotifyConfig",
    "get_dedup_notifier",
    "DedupScheduler",
    "ScheduleConfig",
    "ScheduleStatus",
    "CronParser",
    "get_scheduler",
    "BatchOpsService",
    "BatchSelectCriteria",
    "BatchSelectResult",
    "BatchCleanRequest",
    "BatchCleanResult",
    "get_batch_ops_service",
    "FileOpsService",
    "FileDetail",
    "SetRecommendResult",
    "CleanFileResult",
    "get_file_ops_service",
    "IndexService",
    "get_index_service",
    "set_index_service",
]

_EXPORT_MAP = {
    "BatchCleanRequest": ".batch_ops",
    "BatchCleanResult": ".batch_ops",
    "BatchOpsService": ".batch_ops",
    "BatchSelectCriteria": ".batch_ops",
    "BatchSelectResult": ".batch_ops",
    "get_batch_ops_service": ".batch_ops",
    "Cleaner": ".cleaner",
    "get_cleaner": ".cleaner",
    "reset_cleaner": ".cleaner",
    "CleanFileResult": ".file_ops",
    "FileDetail": ".file_ops",
    "FileOpsService": ".file_ops",
    "SetRecommendResult": ".file_ops",
    "get_file_ops_service": ".file_ops",
    "IndexService": ".index_service",
    "get_index_service": ".index_service",
    "set_index_service": ".index_service",
    "BatchLogActionResult": ".ingest_monitor",
    "IngestMonitor": ".ingest_monitor",
    "LogActionResult": ".ingest_monitor",
    "get_ingest_monitor": ".ingest_monitor",
    "DedupNotifier": ".notifier",
    "NotifyConfig": ".notifier",
    "get_dedup_notifier": ".notifier",
    "MediaScanner": ".scanner",
    "get_media_scanner": ".scanner",
    "reset_media_scanner": ".scanner",
    "CronParser": ".scheduler",
    "DedupScheduler": ".scheduler",
    "ScheduleConfig": ".scheduler",
    "ScheduleStatus": ".scheduler",
    "get_scheduler": ".scheduler",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
