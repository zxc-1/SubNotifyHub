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

from .constants import VIDEO_EXTENSIONS, is_video_file
from .scoring import (
    NormalScoringWeights,
    AdultScoringWeights,
    ScoringConfig,
    ScoreBreakdown,
)
from .media import MediaFile, DuplicateGroup, DetectorConfig
from .scan import ScanOptions, ScanTaskStatus
from .clean import CleanRequest, CleanResult, CleanFileDetail
from .monitor import MonitorConfig, MonitorLog, DuplicateMatch
from .config import DedupConfig
from .whitelist import WhitelistItem, WhitelistData
from .operation import OperationFile, OperationLogEntry, UndoResult
from .schedule import ScheduleConfig, ScheduleStatus
from .template import (
    TemplateWeights,
    RuleTemplate,
    BUILTIN_TEMPLATES,
    get_builtin_template,
)
from .pending import PendingItem, PendingList
from .chart import (
    ChartDataset,
    ChartData,
    PIE_COLORS,
    BAR_COLORS,
    create_pie_chart,
    create_bar_chart,
    create_horizontal_bar_chart,
)
from .batch import (
    BatchSelectCriteria,
    BatchSelectRequest,
    BatchSelectResult,
    BatchCleanRequest,
    BatchCleanResult,
)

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
