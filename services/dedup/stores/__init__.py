"""数据存储层

包含任务存储、扫描结果持久化、配置存储、操作日志等。
仅依赖 models 层。
"""

from .config_store import ConfigStore, ConfigValidationError, get_config_store
from .incremental_store import (
    FileState,
    IncrementalScanResult,
    IncrementalStore,
    ScanState,
    get_incremental_store,
)
from .operation_log import OperationLogStore, get_operation_log_store
from .pending_queue import (
    PendingQueue,
    PendingQueueError,
    get_pending_queue,
    reset_pending_queue,
)
from .scan_store import (
    ScanHistoryEntry,
    ScanResult,
    ScanStore,
    ScanStoreError,
    ScanSummary,
    get_scan_store,
    reset_scan_store,
)
from .task_store import TaskStore, get_task_store
from .template_store import (
    BUILTIN_TEMPLATES,
    RuleTemplate,
    TemplateStore,
    TemplateStoreError,
    get_template_store,
    reset_template_store,
)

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
