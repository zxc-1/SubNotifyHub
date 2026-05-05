"""媒体管理服务模块 - 重复清理、入库监控"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING
from typing import Any as _Any

if TYPE_CHECKING:
    MediaFile: _Any
    DuplicateGroup: _Any
    ScanTaskStatus: _Any
    ScanOptions: _Any
    CleanRequest: _Any
    CleanResult: _Any
    MonitorConfig: _Any
    MonitorLog: _Any
    DuplicateMatch: _Any
    DedupConfig: _Any
    DetectorConfig: _Any
    ScoreBreakdown: _Any
    ScoringConfig: _Any
    NormalScoringWeights: _Any
    AdultScoringWeights: _Any
    VIDEO_EXTENSIONS: _Any
    is_video_file: _Any
    QualityScorer: _Any
    get_scorer: _Any
    DuplicateDetector: _Any
    DetectionResult: _Any
    get_duplicate_detector: _Any
    SimilarityMatcher: _Any
    SimilarMatch: _Any
    SimilarGroup: _Any
    get_similarity_matcher: _Any
    TaskStore: _Any
    get_task_store: _Any
    ConfigStore: _Any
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
    get_template_store: _Any
    ScanSummary: _Any
    ScanHistoryEntry: _Any
    ScanResult: _Any
    ScanStore: _Any
    get_scan_store: _Any
    PendingQueue: _Any
    get_pending_queue: _Any
    MediaScanner: _Any
    get_media_scanner: _Any
    Cleaner: _Any
    get_cleaner: _Any
    reset_cleaner: _Any
    IngestMonitor: _Any
    get_ingest_monitor: _Any
    LogActionResult: _Any
    BatchLogActionResult: _Any
    WhitelistManager: _Any
    get_whitelist_manager: _Any
    DedupNotifier: _Any
    NotifyConfig: _Any
    get_dedup_notifier: _Any
    DedupScheduler: _Any
    ScheduleConfig: _Any
    ScheduleStatus: _Any
    get_scheduler: _Any
    FileOpsService: _Any
    FileDetail: _Any
    SetRecommendResult: _Any
    CleanFileResult: _Any
    get_file_ops_service: _Any
    get_cloud115_client: _Any
    get_cloud115_file_ops: _Any
    get_emby_ops: _Any
    create_cleaner_with_client: _Any
    reset_clients: _Any

__all__ = [
    # Models
    "MediaFile",
    "DuplicateGroup",
    "ScanTaskStatus",
    "ScanOptions",
    "CleanRequest",
    "CleanResult",
    "MonitorConfig",
    "MonitorLog",
    "DuplicateMatch",
    "DedupConfig",
    "DetectorConfig",
    "ScoreBreakdown",
    "ScoringConfig",
    "NormalScoringWeights",
    "AdultScoringWeights",
    "VIDEO_EXTENSIONS",
    "is_video_file",
    # Core
    "QualityScorer",
    "get_scorer",
    "DuplicateDetector",
    "DetectionResult",
    "get_duplicate_detector",
    "SimilarityMatcher",
    "SimilarMatch",
    "SimilarGroup",
    "get_similarity_matcher",
    # Stores
    "TaskStore",
    "get_task_store",
    "ConfigStore",
    "get_config_store",
    "OperationLogStore",
    "get_operation_log_store",
    "IncrementalStore",
    "ScanState",
    "FileState",
    "IncrementalScanResult",
    "get_incremental_store",
    # 规则模板
    "RuleTemplate",
    "TemplateStore",
    "get_template_store",
    # 扫描结果存储
    "ScanSummary",
    "ScanHistoryEntry",
    "ScanResult",
    "ScanStore",
    "get_scan_store",
    # 待确认队列
    "PendingQueue",
    "get_pending_queue",
    # Services
    "MediaScanner",
    "get_media_scanner",
    "Cleaner",
    "get_cleaner",
    "reset_cleaner",
    "IngestMonitor",
    "get_ingest_monitor",
    "LogActionResult",
    "BatchLogActionResult",
    "WhitelistManager",
    "get_whitelist_manager",
    "DedupNotifier",
    "NotifyConfig",
    "get_dedup_notifier",
    # 定时任务
    "DedupScheduler",
    "ScheduleConfig",
    "ScheduleStatus",
    "get_scheduler",
    # 单文件操作
    "FileOpsService",
    "FileDetail",
    "SetRecommendResult",
    "CleanFileResult",
    "get_file_ops_service",
    # 工厂函数
    "get_cloud115_client",
    "get_cloud115_file_ops",
    "get_emby_ops",
    "create_cleaner_with_client",
    "reset_clients",
]

_EXPORT_MAP = {
    # core
    "QualityScorer": ".core",
    "get_scorer": ".core",
    "DuplicateDetector": ".core",
    "DetectionResult": ".core",
    "get_duplicate_detector": ".core",
    "SimilarityMatcher": ".core",
    "SimilarMatch": ".core",
    "SimilarGroup": ".core",
    "get_similarity_matcher": ".core",
    # factory
    "get_cloud115_client": ".factory",
    "get_cloud115_file_ops": ".factory",
    "get_emby_ops": ".factory",
    "create_cleaner_with_client": ".factory",
    "reset_clients": ".factory",
    # models
    "MediaFile": ".models",
    "DuplicateGroup": ".models",
    "ScanTaskStatus": ".models",
    "ScanOptions": ".models",
    "CleanRequest": ".models",
    "CleanResult": ".models",
    "MonitorConfig": ".models",
    "MonitorLog": ".models",
    "DuplicateMatch": ".models",
    "DedupConfig": ".models",
    "DetectorConfig": ".models",
    "ScoreBreakdown": ".models",
    "ScoringConfig": ".models",
    "NormalScoringWeights": ".models",
    "AdultScoringWeights": ".models",
    "VIDEO_EXTENSIONS": ".models",
    "is_video_file": ".models",
    # stores
    "TaskStore": ".stores",
    "get_task_store": ".stores",
    "ConfigStore": ".stores",
    "get_config_store": ".stores",
    "OperationLogStore": ".stores",
    "get_operation_log_store": ".stores",
    "IncrementalStore": ".stores",
    "ScanState": ".stores",
    "FileState": ".stores",
    "IncrementalScanResult": ".stores",
    "get_incremental_store": ".stores",
    "RuleTemplate": ".stores",
    "TemplateStore": ".stores",
    "get_template_store": ".stores",
    "ScanSummary": ".stores",
    "ScanHistoryEntry": ".stores",
    "ScanResult": ".stores",
    "ScanStore": ".stores",
    "get_scan_store": ".stores",
    "PendingQueue": ".stores",
    "get_pending_queue": ".stores",
    # services
    "MediaScanner": ".services",
    "get_media_scanner": ".services",
    "Cleaner": ".services",
    "get_cleaner": ".services",
    "reset_cleaner": ".services",
    "IngestMonitor": ".services",
    "get_ingest_monitor": ".services",
    "LogActionResult": ".services",
    "BatchLogActionResult": ".services",
    "WhitelistManager": ".services",
    "get_whitelist_manager": ".services",
    "DedupNotifier": ".services",
    "NotifyConfig": ".services",
    "get_dedup_notifier": ".services",
    "DedupScheduler": ".services",
    "ScheduleConfig": ".services",
    "ScheduleStatus": ".services",
    "get_scheduler": ".services",
    "FileOpsService": ".services",
    "FileDetail": ".services",
    "SetRecommendResult": ".services",
    "CleanFileResult": ".services",
    "get_file_ops_service": ".services",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
