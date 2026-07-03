# -*- coding: utf-8 -*-
"""Batch 10 (M3): Pydantic ResponseModel schemas for dedup API.

包结构 (一个 module 一个文件, 便于导航与 PR 局部变更):

- ``_envelope.py`` — 通用泛型 envelope ``DedupSuccessEnvelope[T]`` (handler 返回的 3 键内层)
- ``monitor.py`` / ``scan.py`` / ``templates.py``
- ``history.py`` / ``operations.py`` / ``files.py``
- ``config.py`` / ``clean.py`` / ``sources.py``

本 ``__init__.py`` 把所有 schema 名字汇聚为一个 flat 命名空间, 调用方
``from services.dedup.api._schemas import GetMonitorConfigResponse`` 一律有效。
"""

from __future__ import annotations

from ._envelope import DedupSuccessEnvelope
from ._shared import MediaFileItem, ScoreBreakdownItem
from .clean import (
    CleanFailedFileItem,
    CleanResponse,
    CleanResultData,
    ExportDuplicatesData,
    ExportDuplicatesResponse,
    ExportFileItem,
    ExportGroupItem,
)
from .config import (
    AdultScoringWeightsItem,
    ConfigStatusData,
    DedupConfigData,
    DedupConfigUpdatedData,
    GetConfigStatusResponse,
    GetDedupConfigResponse,
    IntegrationItem,
    NormalScoringWeightsItem,
    ScoringConfigItem,
    UpdateDedupConfigResponse,
)
from .files import (
    CleanFileResponse,
    FileCleanData,
    FileDetailData,
    FileRecommendData,
    FileThumbnailData,
    GetFileDetailResponse,
    GetFileThumbnailResponse,
    SetFileRecommendedResponse,
)
from .groups import (
    GetGroupDetailResponse,
    GetGroupsListResponse,
    GroupDetailData,
    GroupFileItem,
    GroupFileScoreBreakdownItem,
    GroupFiltersItem,
    GroupListData,
    GroupSummaryItem,
)
from .history import (
    DeleteScanHistoryResponse,
    GetScanHistoryResponse,
    LoadScanHistoryResponse,
    ScanHistoryDeletedData,
    ScanHistoryGroupItem,
    ScanHistoryItem,
    ScanHistoryListData,
    ScanHistoryLoadData,
    ScanOptionsItem,
    ScanSummaryItem,
)
from .monitor import (
    GetMonitorConfigResponse,
    GetMonitorLogDetailResponse,
    GetMonitorLogsPendingResponse,
    GetMonitorLogsResponse,
    MonitorConfigData,
    MonitorConfigUpdateData,
    MonitorLogActionData,
    MonitorLogActionResponse,
    MonitorLogBatchData,
    MonitorLogBatchResponse,
    MonitorLogBatchResultItem,
    MonitorLogDetailData,
    MonitorLogItem,
    MonitorLogPendingItem,
    MonitorLogsData,
    MonitorLogsPendingData,
    UpdateMonitorConfigResponse,
)
from .operations import (
    GetOperationDetailResponse,
    GetOperationsResponse,
    OperationDetailData,
    OperationFileItem,
    OperationLogItem,
    OperationLogsListData,
    OperationUndoData,
    UndoOperationResponse,
)
from .scan import (
    CancelScanResponse,
    GetScanActiveResponse,
    GetScanStatusResponse,
    PauseScanResponse,
    ResumeScanResponse,
    ScanActiveData,
    ScanActiveNoTaskData,
    ScanActiveTaskData,
    ScanCancelData,
    ScanPauseData,
    ScanResumeData,
    ScanStartData,
    ScanStatusData,
    StartScanResponse,
)
from .sources import (
    Cloud115DownpathItem,
    Cloud115DownpathsData,
    Cloud115FolderItem,
    Cloud115FoldersData,
    EmbyLibrariesData,
    EmbyLibraryItem,
    GetCloud115DownpathsResponse,
    GetCloud115FoldersResponse,
    GetEmbyLibrariesResponse,
)
from .templates import (
    CreateTemplateResponse,
    DeleteTemplateResponse,
    GetTemplateDetailResponse,
    GetTemplatesResponse,
    SetActiveTemplateResponse,
    TemplateActivatedData,
    TemplateCreatedData,
    TemplateDeletedData,
    TemplateDetailData,
    TemplateListItem,
    TemplatesListData,
)

__all__ = [
    # envelope
    "DedupSuccessEnvelope",
    # shared
    "ScoreBreakdownItem",
    "MediaFileItem",
    # monitor
    "MonitorConfigData",
    "MonitorConfigUpdateData",
    "MonitorLogItem",
    "MonitorLogsData",
    "MonitorLogPendingItem",
    "MonitorLogsPendingData",
    "MonitorLogDetailData",
    "MonitorLogActionData",
    "MonitorLogBatchResultItem",
    "MonitorLogBatchData",
    "GetMonitorConfigResponse",
    "UpdateMonitorConfigResponse",
    "GetMonitorLogsResponse",
    "GetMonitorLogsPendingResponse",
    "GetMonitorLogDetailResponse",
    "MonitorLogActionResponse",
    "MonitorLogBatchResponse",
    # scan
    "ScanStartData",
    "ScanActiveNoTaskData",
    "ScanActiveTaskData",
    "ScanActiveData",
    "GetScanActiveResponse",
    "ScanStatusData",
    "ScanCancelData",
    "ScanPauseData",
    "ScanResumeData",
    "StartScanResponse",
    "GetScanStatusResponse",
    "CancelScanResponse",
    "PauseScanResponse",
    "ResumeScanResponse",
    # templates
    "TemplateListItem",
    "TemplatesListData",
    "TemplateDetailData",
    "TemplateCreatedData",
    "TemplateDeletedData",
    "TemplateActivatedData",
    "GetTemplatesResponse",
    "GetTemplateDetailResponse",
    "CreateTemplateResponse",
    "DeleteTemplateResponse",
    "SetActiveTemplateResponse",
    # history
    "ScanOptionsItem",
    "ScanSummaryItem",
    "ScanHistoryGroupItem",
    "ScanHistoryItem",
    "ScanHistoryListData",
    "ScanHistoryLoadData",
    "ScanHistoryDeletedData",
    "GetScanHistoryResponse",
    "LoadScanHistoryResponse",
    "DeleteScanHistoryResponse",
    # operations
    "OperationLogItem",
    "OperationLogsListData",
    "OperationFileItem",
    "OperationDetailData",
    "OperationUndoData",
    "GetOperationsResponse",
    "GetOperationDetailResponse",
    "UndoOperationResponse",
    # files
    "FileDetailData",
    "FileRecommendData",
    "FileCleanData",
    "FileThumbnailData",
    "GetFileDetailResponse",
    "SetFileRecommendedResponse",
    "CleanFileResponse",
    "GetFileThumbnailResponse",
    # groups
    "GroupSummaryItem",
    "GroupFiltersItem",
    "GroupListData",
    "GroupFileScoreBreakdownItem",
    "GroupFileItem",
    "GroupDetailData",
    "GetGroupsListResponse",
    "GetGroupDetailResponse",
    # config
    "IntegrationItem",
    "ConfigStatusData",
    "NormalScoringWeightsItem",
    "AdultScoringWeightsItem",
    "ScoringConfigItem",
    "DedupConfigData",
    "DedupConfigUpdatedData",
    "GetConfigStatusResponse",
    "GetDedupConfigResponse",
    "UpdateDedupConfigResponse",
    # clean
    "CleanFailedFileItem",
    "CleanResultData",
    "CleanResponse",
    "ExportFileItem",
    "ExportGroupItem",
    "ExportDuplicatesData",
    "ExportDuplicatesResponse",
    # sources
    "Cloud115DownpathItem",
    "Cloud115DownpathsData",
    "Cloud115FolderItem",
    "Cloud115FoldersData",
    "EmbyLibraryItem",
    "EmbyLibrariesData",
    "GetCloud115DownpathsResponse",
    "GetCloud115FoldersResponse",
    "GetEmbyLibrariesResponse",
]
