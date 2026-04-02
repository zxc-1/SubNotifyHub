"""数据存储层

包含任务存储、扫描结果持久化、配置存储、操作日志等。
仅依赖 models 层。
"""

from __future__ import annotations

from importlib import import_module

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
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
