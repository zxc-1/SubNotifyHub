"""数据存储层

包含任务存储、扫描结果持久化、配置存储、操作日志等。
仅依赖 models 层。
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING
from typing import Any as _Any

if TYPE_CHECKING:
    TaskStore: _Any
    get_task_store: _Any
    ConfigStore: _Any
    ConfigValidationError: _Any
    get_config_store: _Any
    OperationLogStore: _Any
    get_operation_log_store: _Any
    IncrementalStore: _Any
    ScanState: _Any
    FileState: _Any
    IncrementalScanResult: _Any
    get_incremental_store: _Any
    RuleTemplate: _Any
    TemplateStore: _Any
    TemplateStoreError: _Any
    BUILTIN_TEMPLATES: _Any
    get_template_store: _Any
    reset_template_store: _Any
    ScanSummary: _Any
    ScanHistoryEntry: _Any
    ScanResult: _Any
    ScanStore: _Any
    ScanStoreError: _Any
    get_scan_store: _Any
    reset_scan_store: _Any
    PendingQueue: _Any
    PendingQueueError: _Any
    get_pending_queue: _Any
    reset_pending_queue: _Any
    MonitorLogStore: _Any
    get_monitor_log_store: _Any
    reset_monitor_log_store: _Any

__all__ = [
    "TaskStore",
    "get_task_store",
    "ConfigStore",
    "ConfigValidationError",
    "get_config_store",
    "OperationLogStore",
    "get_operation_log_store",
    "IncrementalStore",
    "ScanState",
    "FileState",
    "IncrementalScanResult",
    "get_incremental_store",
    "RuleTemplate",
    "TemplateStore",
    "TemplateStoreError",
    "BUILTIN_TEMPLATES",
    "get_template_store",
    "reset_template_store",
    "ScanSummary",
    "ScanHistoryEntry",
    "ScanResult",
    "ScanStore",
    "ScanStoreError",
    "get_scan_store",
    "reset_scan_store",
    "PendingQueue",
    "PendingQueueError",
    "get_pending_queue",
    "reset_pending_queue",
    "MonitorLogStore",
    "get_monitor_log_store",
    "reset_monitor_log_store",
]

_EXPORT_MAP = {
    "TaskStore": ".task_store",
    "get_task_store": ".task_store",
    "ConfigStore": ".config_store",
    "ConfigValidationError": ".config_store",
    "get_config_store": ".config_store",
    "OperationLogStore": ".operation_log",
    "get_operation_log_store": ".operation_log",
    "IncrementalStore": ".incremental_store",
    "ScanState": ".incremental_store",
    "FileState": ".incremental_store",
    "IncrementalScanResult": ".incremental_store",
    "get_incremental_store": ".incremental_store",
    "RuleTemplate": ".template_store",
    "TemplateStore": ".template_store",
    "TemplateStoreError": ".template_store",
    "BUILTIN_TEMPLATES": ".template_store",
    "get_template_store": ".template_store",
    "reset_template_store": ".template_store",
    "ScanSummary": ".scan_store",
    "ScanHistoryEntry": ".scan_store",
    "ScanResult": ".scan_store",
    "ScanStore": ".scan_store",
    "ScanStoreError": ".scan_store",
    "get_scan_store": ".scan_store",
    "reset_scan_store": ".scan_store",
    "PendingQueue": ".pending_queue",
    "PendingQueueError": ".pending_queue",
    "get_pending_queue": ".pending_queue",
    "reset_pending_queue": ".pending_queue",
    "MonitorLogStore": ".monitor_log_store",
    "get_monitor_log_store": ".monitor_log_store",
    "reset_monitor_log_store": ".monitor_log_store",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
