"""媒体管理服务模块 - 重复清理、入库监控"""

from __future__ import annotations

from importlib import import_module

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
