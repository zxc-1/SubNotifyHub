"""数据模型包

按功能模块化拆分的数据模型，包含：
- constants: 常量定义
- scoring: 评分相关模型
- media: 媒体文件模型
- scan: 扫描任务模型
- clean: 清理操作模型
- monitor: 入库监控模型
- config: 配置模型
- operation: 操作日志模型
- template: 规则模板模型
- chart: 图表数据模型
- batch: 批量操作模型
"""

from __future__ import annotations

from .batch import BatchCleanRequest, BatchCleanResult, BatchSelectCriteria, BatchSelectRequest, BatchSelectResult
from .chart import BAR_COLORS, PIE_COLORS, ChartData, ChartDataset, create_bar_chart, create_horizontal_bar_chart, create_pie_chart
from .clean import CleanFileDetail, CleanRequest, CleanResult
from .clean_plan import (
    CleanExecutionItem,
    CleanExecutionResult,
    CleanPlan,
    CleanPlanItem,
    CleanPlanSummary,
    FileFingerprint,
)
from .config import DedupConfig
from .constants import VIDEO_EXTENSIONS, is_video_file
from .index import GroupPage, GroupPageQuery, IndexedFile, IndexedGroup, IndexedGroupDetail, IndexState, StrmCatalogRow
from .media import DetectorConfig, DuplicateGroup, MediaFile
from .monitor import DuplicateMatch, MonitorConfig, MonitorLog
from .operation import OperationFile, OperationLogEntry, UndoResult
from .provenance import MediaProvenance
from .scan import ScanOptions, ScanTaskStatus
from .scoring import AdultScoringWeights, NormalScoringWeights, ScoreBreakdown, ScoringConfig
from .template import BUILTIN_TEMPLATES, RuleTemplate, TemplateWeights, get_builtin_template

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
    # result index
    "IndexedGroup",
    "IndexedFile",
    "IndexedGroupDetail",
    "StrmCatalogRow",
    "IndexState",
    "GroupPageQuery",
    "GroupPage",
    # scan
    "ScanOptions",
    "ScanTaskStatus",
    # clean
    "CleanRequest",
    "CleanResult",
    "CleanFileDetail",
    "CleanPlan",
    "CleanPlanItem",
    "CleanPlanSummary",
    "CleanExecutionItem",
    "CleanExecutionResult",
    "FileFingerprint",
    "MediaProvenance",
    # monitor
    "MonitorConfig",
    "MonitorLog",
    "DuplicateMatch",
    # config
    "DedupConfig",
    # operation
    "OperationFile",
    "OperationLogEntry",
    "UndoResult",
    # template
    "TemplateWeights",
    "RuleTemplate",
    "BUILTIN_TEMPLATES",
    "get_builtin_template",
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


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
