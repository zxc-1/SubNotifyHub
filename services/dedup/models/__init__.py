"""数据模型包

按功能模块化拆分的数据模型，包含：
- constants: 常量定义
- scoring: 评分相关模型
- media: 媒体文件模型
- scan: 扫描任务模型
- clean: 清理操作模型
- monitor: 入库监控模型
- config: 配置模型
- whitelist: 白名单模型
- operation: 操作日志模型
- schedule: 定时任务模型
- template: 规则模板模型
- pending: 待确认队列模型
- chart: 图表数据模型
- batch: 批量操作模型
"""

from __future__ import annotations

from importlib import import_module

__all__ = [
    # constants
    "VIDEO_EXTENSIONS",
    "is_video_file",
    # scoring
    "NormalScoringWeights",
    "AdultScoringWeights",
    "ScoringConfig",
    "ScoreBreakdown",
    # media
    "MediaFile",
    "DuplicateGroup",
    "DetectorConfig",
    # scan
    "ScanOptions",
    "ScanTaskStatus",
    # clean
    "CleanRequest",
    "CleanResult",
    "CleanFileDetail",
    # monitor
    "MonitorConfig",
    "MonitorLog",
    "DuplicateMatch",
    # config
    "DedupConfig",
    # whitelist
    "WhitelistItem",
    "WhitelistData",
    # operation
    "OperationFile",
    "OperationLogEntry",
    "UndoResult",
    # schedule
    "ScheduleConfig",
    "ScheduleStatus",
    # template
    "TemplateWeights",
    "RuleTemplate",
    "BUILTIN_TEMPLATES",
    "get_builtin_template",
    # pending
    "PendingItem",
    "PendingList",
    # chart
    "ChartDataset",
    "ChartData",
    "PIE_COLORS",
    "BAR_COLORS",
    "create_pie_chart",
    "create_bar_chart",
    "create_horizontal_bar_chart",
    # batch
    "BatchSelectCriteria",
    "BatchSelectRequest",
    "BatchSelectResult",
    "BatchCleanRequest",
    "BatchCleanResult",
]

_EXPORT_MAP = {
    "VIDEO_EXTENSIONS": ".constants",
    "is_video_file": ".constants",
    "NormalScoringWeights": ".scoring",
    "AdultScoringWeights": ".scoring",
    "ScoringConfig": ".scoring",
    "ScoreBreakdown": ".scoring",
    "MediaFile": ".media",
    "DuplicateGroup": ".media",
    "DetectorConfig": ".media",
    "ScanOptions": ".scan",
    "ScanTaskStatus": ".scan",
    "CleanRequest": ".clean",
    "CleanResult": ".clean",
    "CleanFileDetail": ".clean",
    "MonitorConfig": ".monitor",
    "MonitorLog": ".monitor",
    "DuplicateMatch": ".monitor",
    "DedupConfig": ".config",
    "WhitelistItem": ".whitelist",
    "WhitelistData": ".whitelist",
    "OperationFile": ".operation",
    "OperationLogEntry": ".operation",
    "UndoResult": ".operation",
    "ScheduleConfig": ".schedule",
    "ScheduleStatus": ".schedule",
    "TemplateWeights": ".template",
    "RuleTemplate": ".template",
    "BUILTIN_TEMPLATES": ".template",
    "get_builtin_template": ".template",
    "PendingItem": ".pending",
    "PendingList": ".pending",
    "ChartDataset": ".chart",
    "ChartData": ".chart",
    "PIE_COLORS": ".chart",
    "BAR_COLORS": ".chart",
    "create_pie_chart": ".chart",
    "create_bar_chart": ".chart",
    "create_horizontal_bar_chart": ".chart",
    "BatchSelectCriteria": ".batch",
    "BatchSelectRequest": ".batch",
    "BatchSelectResult": ".batch",
    "BatchCleanRequest": ".batch",
    "BatchCleanResult": ".batch",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
