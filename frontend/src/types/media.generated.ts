// 由 scripts/gen-media-types.mjs 从原生媒体后端合同生成，不要手改；合同变了就重新运行 pnpm gen:media-types。
// media-contract-sha256: ac4008e8e63718e10e7c345fd03de518c5ec2c71d3a86aad820c5136a9a9bd74
// media-contract-paths: 184
// media-contract-operations: 219
export type paths = Record<string, never>;
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** AcquisitionFeatures */
        AcquisitionFeatures: {
            native_receive: components["schemas"]["FeatureView"];
            pan115_offline: components["schemas"]["FeatureView"];
            pan115_receive: components["schemas"]["FeatureView"];
            rapid: components["schemas"]["FeatureView"];
        };
        /** AnalysisRef */
        AnalysisRef: {
            /** Analysis Id */
            analysis_id: string;
            /** Revision */
            revision: number;
        };
        /** ApiResponse[ArtifactView] */
        ApiResponse_ArtifactView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ArtifactView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[BatchEditResult] */
        ApiResponse_BatchEditResult_: {
            /** @description 响应数据 */
            data?: components["schemas"]["BatchEditResult"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[BatchRunPage] */
        ApiResponse_BatchRunPage_: {
            /** @description 响应数据 */
            data?: components["schemas"]["BatchRunPage"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[CapabilitiesView] */
        ApiResponse_CapabilitiesView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["CapabilitiesView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[CleanupResult] */
        ApiResponse_CleanupResult_: {
            /** @description 响应数据 */
            data?: components["schemas"]["CleanupResult"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Cleared] */
        ApiResponse_Cleared_: {
            /** @description 响应数据 */
            data?: components["schemas"]["Cleared"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Cloud189Manifest] */
        ApiResponse_Cloud189Manifest_: {
            /** @description 响应数据 */
            data?: components["schemas"]["Cloud189Manifest"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[CloudAccountUsageView] */
        ApiResponse_CloudAccountUsageView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["CloudAccountUsageView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[CloudAccountView] */
        ApiResponse_CloudAccountView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["CloudAccountView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[CommandPage[CommandHistoryItem]] */
        ApiResponse_CommandPage_CommandHistoryItem__: {
            /** @description 响应数据 */
            data?: components["schemas"]["CommandPage_CommandHistoryItem_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[CommandPage[TelegramCommandView]] */
        ApiResponse_CommandPage_TelegramCommandView__: {
            /** @description 响应数据 */
            data?: components["schemas"]["CommandPage_TelegramCommandView_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ConfigView] */
        ApiResponse_ConfigView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ConfigView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ConversionPreview] */
        ApiResponse_ConversionPreview_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ConversionPreview"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ConvertTaskResponse] */
        ApiResponse_ConvertTaskResponse_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ConvertTaskResponse"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[CreateResult] */
        ApiResponse_CreateResult_: {
            /** @description 响应数据 */
            data?: components["schemas"]["CreateResult"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[DefinitionSummary] */
        ApiResponse_DefinitionSummary_: {
            /** @description 响应数据 */
            data?: components["schemas"]["DefinitionSummary"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[DeliveryReceipt] */
        ApiResponse_DeliveryReceipt_: {
            /** @description 响应数据 */
            data?: components["schemas"]["DeliveryReceipt"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[DeliveryView] */
        ApiResponse_DeliveryView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["DeliveryView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[DictionaryView] */
        ApiResponse_DictionaryView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["DictionaryView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Directories] */
        ApiResponse_Directories_: {
            /** @description 响应数据 */
            data?: components["schemas"]["Directories"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[DirectoryPreviewView] */
        ApiResponse_DirectoryPreviewView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["DirectoryPreviewView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[EmbyDeletionReconcileView] */
        ApiResponse_EmbyDeletionReconcileView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["EmbyDeletionReconcileView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[EmbyItemSyncView] */
        ApiResponse_EmbyItemSyncView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["EmbyItemSyncView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[EmbyServerView] */
        ApiResponse_EmbyServerView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["EmbyServerView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ExportView] */
        ApiResponse_ExportView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ExportView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[GenerationResult] */
        ApiResponse_GenerationResult_: {
            /** @description 响应数据 */
            data?: components["schemas"]["GenerationResult"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[GrantList] */
        ApiResponse_GrantList_: {
            /** @description 响应数据 */
            data?: components["schemas"]["GrantList"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[GrantView] */
        ApiResponse_GrantView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["GrantView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[HealthView] */
        ApiResponse_HealthView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["HealthView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[HistoryPage] */
        ApiResponse_HistoryPage_: {
            /** @description 响应数据 */
            data?: components["schemas"]["HistoryPage"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ImportPreviewView] */
        ApiResponse_ImportPreviewView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ImportPreviewView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ImportResult] */
        ApiResponse_ImportResult_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ImportResult"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ImportView] */
        ApiResponse_ImportView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ImportView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[JobView] */
        ApiResponse_JobView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["JobView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[LatestShareView] */
        ApiResponse_LatestShareView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["LatestShareView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[LegacyRulesView] */
        ApiResponse_LegacyRulesView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["LegacyRulesView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[LivePage[DeliveryView]] */
        ApiResponse_LivePage_DeliveryView__: {
            /** @description 响应数据 */
            data?: components["schemas"]["LivePage_DeliveryView_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[LivePage[JobView]] */
        ApiResponse_LivePage_JobView__: {
            /** @description 响应数据 */
            data?: components["schemas"]["LivePage_JobView_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[LivePage[SubscriptionView]] */
        ApiResponse_LivePage_SubscriptionView__: {
            /** @description 响应数据 */
            data?: components["schemas"]["LivePage_SubscriptionView_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[MaintenancePage] */
        ApiResponse_MaintenancePage_: {
            /** @description 响应数据 */
            data?: components["schemas"]["MaintenancePage"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[MaintenanceView] */
        ApiResponse_MaintenanceView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["MaintenanceView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ManualSourceChange] */
        ApiResponse_ManualSourceChange_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ManualSourceChange"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ManualSourcesView] */
        ApiResponse_ManualSourcesView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ManualSourcesView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[MonitorView] */
        ApiResponse_MonitorView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["MonitorView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[NoneType] */
        ApiResponse_NoneType_: {
            /**
             * Data
             * @description 响应数据
             */
            data?: null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[NotificationStatus] */
        ApiResponse_NotificationStatus_: {
            /** @description 响应数据 */
            data?: components["schemas"]["NotificationStatus"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[NotificationTestResult] */
        ApiResponse_NotificationTestResult_: {
            /** @description 响应数据 */
            data?: components["schemas"]["NotificationTestResult"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[OrganizationConfigView] */
        ApiResponse_OrganizationConfigView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["OrganizationConfigView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[OrganizationTemplateList] */
        ApiResponse_OrganizationTemplateList_: {
            /** @description 响应数据 */
            data?: components["schemas"]["OrganizationTemplateList"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Page[ArtifactView]] */
        ApiResponse_Page_ArtifactView__: {
            /** @description 响应数据 */
            data?: components["schemas"]["Page_ArtifactView_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Page[CatalogTitle]] */
        ApiResponse_Page_CatalogTitle__: {
            /** @description 响应数据 */
            data?: components["schemas"]["Page_CatalogTitle_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Page[ConvertTaskResponse]] */
        ApiResponse_Page_ConvertTaskResponse__: {
            /** @description 响应数据 */
            data?: components["schemas"]["Page_ConvertTaskResponse_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Page[EventView]] */
        ApiResponse_Page_EventView__: {
            /** @description 响应数据 */
            data?: components["schemas"]["Page_EventView_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Page[JobView]] */
        ApiResponse_Page_JobView__: {
            /** @description 响应数据 */
            data?: components["schemas"]["Page_JobView_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Page[PlanActionView]] */
        ApiResponse_Page_PlanActionView__: {
            /** @description 响应数据 */
            data?: components["schemas"]["Page_PlanActionView_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Page[ProfileView]] */
        ApiResponse_Page_ProfileView__: {
            /** @description 响应数据 */
            data?: components["schemas"]["Page_ProfileView_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Page[StrmTaskView]] */
        ApiResponse_Page_StrmTaskView__: {
            /** @description 响应数据 */
            data?: components["schemas"]["Page_StrmTaskView_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Page[SubscriptionItemView]] */
        ApiResponse_Page_SubscriptionItemView__: {
            /** @description 响应数据 */
            data?: components["schemas"]["Page_SubscriptionItemView_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Page[_Entry]] */
        ApiResponse_Page__Entry__: {
            /** @description 响应数据 */
            data?: components["schemas"]["Page__Entry_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Page[_SnapshotEntry]] */
        ApiResponse_Page__SnapshotEntry__: {
            /** @description 响应数据 */
            data?: components["schemas"]["Page__SnapshotEntry_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[PasswordView] */
        ApiResponse_PasswordView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["PasswordView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[PlanView] */
        ApiResponse_PlanView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["PlanView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[PreviewView] */
        ApiResponse_PreviewView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["PreviewView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Preview] */
        ApiResponse_Preview_: {
            /** @description 响应数据 */
            data?: components["schemas"]["Preview-Output"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ProbeResult] */
        ApiResponse_ProbeResult_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ProbeResult"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ProfileView] */
        ApiResponse_ProfileView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ProfileView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[QueueView] */
        ApiResponse_QueueView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["QueueView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ReceiptView] */
        ApiResponse_ReceiptView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ReceiptView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ReceivePage] */
        ApiResponse_ReceivePage_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ReceivePage"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ReferenceView] */
        ApiResponse_ReferenceView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ReferenceView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[RenameTemplateList] */
        ApiResponse_RenameTemplateList_: {
            /** @description 响应数据 */
            data?: components["schemas"]["RenameTemplateList"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[RulePage] */
        ApiResponse_RulePage_: {
            /** @description 响应数据 */
            data?: components["schemas"]["RulePage"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[RuleView] */
        ApiResponse_RuleView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["RuleView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[SampleParameters] */
        ApiResponse_SampleParameters_: {
            /** @description 响应数据 */
            data?: components["schemas"]["SampleParameters"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ShareAnalysisView] */
        ApiResponse_ShareAnalysisView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ShareAnalysisView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ShareCorrectedFile] */
        ApiResponse_ShareCorrectedFile_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ShareCorrectedFile"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ShareCorrected] */
        ApiResponse_ShareCorrected_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ShareCorrected"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ShareFilePage] */
        ApiResponse_ShareFilePage_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ShareFilePage"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ShareGroupPage] */
        ApiResponse_ShareGroupPage_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ShareGroupPage"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[StrmTaskView] */
        ApiResponse_StrmTaskView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["StrmTaskView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[StrmUrlParameterView] */
        ApiResponse_StrmUrlParameterView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["StrmUrlParameterView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[SubscriptionDefaultsView] */
        ApiResponse_SubscriptionDefaultsView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["SubscriptionDefaultsView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[SubscriptionRecommendations] */
        ApiResponse_SubscriptionRecommendations_: {
            /** @description 响应数据 */
            data?: components["schemas"]["SubscriptionRecommendations"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[SubscriptionView] */
        ApiResponse_SubscriptionView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["SubscriptionView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[TaskCenterSummary] */
        ApiResponse_TaskCenterSummary_: {
            /** @description 响应数据 */
            data?: components["schemas"]["TaskCenterSummary"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[TaskPage] */
        ApiResponse_TaskPage_: {
            /** @description 响应数据 */
            data?: components["schemas"]["TaskPage"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[TaskView] */
        ApiResponse_TaskView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["TaskView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[TelegramCommandView] */
        ApiResponse_TelegramCommandView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["TelegramCommandView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[TemplateHistory] */
        ApiResponse_TemplateHistory_: {
            /** @description 响应数据 */
            data?: components["schemas"]["TemplateHistory"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[TemplatePreview] */
        ApiResponse_TemplatePreview_: {
            /** @description 响应数据 */
            data?: components["schemas"]["TemplatePreview"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[TemplateView] */
        ApiResponse_TemplateView_: {
            /** @description 响应数据 */
            data?: components["schemas"]["TemplateView"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Union[CatalogTitle, CatalogSeason]] */
        ApiResponse_Union_CatalogTitle__CatalogSeason__: {
            /**
             * Data
             * @description 响应数据
             */
            data?: components["schemas"]["CatalogTitle"] | components["schemas"]["CatalogSeason"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Union[CursorTasks[TaskCenterMediaJob], CursorTasks[TaskCenterRapidTask], DedupTasks, UnavailableTasks]] */
        ApiResponse_Union_CursorTasks_TaskCenterMediaJob___CursorTasks_TaskCenterRapidTask___DedupTasks__UnavailableTasks__: {
            /**
             * Data
             * @description 响应数据
             */
            data?: components["schemas"]["CursorTasks_TaskCenterMediaJob_"] | components["schemas"]["CursorTasks_TaskCenterRapidTask_"] | components["schemas"]["DedupTasks"] | components["schemas"]["UnavailableTasks"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Union[MediaTaskActionReceipt, TaskCenterRapidTask, RapidRetryReceipt, DedupCancelReceipt]] */
        ApiResponse_Union_MediaTaskActionReceipt__TaskCenterRapidTask__RapidRetryReceipt__DedupCancelReceipt__: {
            /**
             * Data
             * @description 响应数据
             */
            data?: components["schemas"]["MediaTaskActionReceipt"] | components["schemas"]["TaskCenterRapidTask"] | components["schemas"]["RapidRetryReceipt"] | components["schemas"]["DedupCancelReceipt"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[Union[TaskCenterMediaJob, TaskCenterRapidTask, TaskCenterDedupTask]] */
        ApiResponse_Union_TaskCenterMediaJob__TaskCenterRapidTask__TaskCenterDedupTask__: {
            /**
             * Data
             * @description 响应数据
             */
            data?: components["schemas"]["TaskCenterMediaJob"] | components["schemas"]["TaskCenterRapidTask"] | components["schemas"]["TaskCenterDedupTask"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[ZombieCleanupResult] */
        ApiResponse_ZombieCleanupResult_: {
            /** @description 响应数据 */
            data?: components["schemas"]["ZombieCleanupResult"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Access] */
        ApiResponse__Access_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Access"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Account] */
        ApiResponse__Account_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Account"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Analysis] */
        ApiResponse__Analysis_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Analysis"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Authorization] */
        ApiResponse__Authorization_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Authorization"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Binding] */
        ApiResponse__Binding_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Binding"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Challenge] */
        ApiResponse__Challenge_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Challenge"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Channels] */
        ApiResponse__Channels_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Channels"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Confirmed] */
        ApiResponse__Confirmed_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Confirmed"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_CorrectedFile] */
        ApiResponse__CorrectedFile_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_CorrectedFile"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Corrected] */
        ApiResponse__Corrected_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Corrected"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_CredentialResponse] */
        ApiResponse__CredentialResponse_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_CredentialResponse"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Disconnect] */
        ApiResponse__Disconnect_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Disconnect"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_FilePage] */
        ApiResponse__FilePage_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_FilePage"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_GroupPage] */
        ApiResponse__GroupPage_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_GroupPage"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_JobReceipt] */
        ApiResponse__JobReceipt_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_JobReceipt"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_LatestDirectory] */
        ApiResponse__LatestDirectory_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_LatestDirectory"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Logout] */
        ApiResponse__Logout_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Logout"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Page[_Candidate]] */
        ApiResponse__Page__Candidate__: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Page__Candidate_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Page[_Source]] */
        ApiResponse__Page__Source__: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Page__Source_"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_QrChallenge] */
        ApiResponse__QrChallenge_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_QrChallenge"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Session] */
        ApiResponse__Session_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Session"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Snapshot] */
        ApiResponse__Snapshot_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Snapshot"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[_Summary] */
        ApiResponse__Summary_: {
            /** @description 响应数据 */
            data?: components["schemas"]["_Summary"] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[dict] */
        ApiResponse_dict_: {
            /**
             * Data
             * @description 响应数据
             */
            data?: {
                [key: string]: unknown;
            } | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[list[CloudAccountView]] */
        ApiResponse_list_CloudAccountView__: {
            /**
             * Data
             * @description 响应数据
             */
            data?: components["schemas"]["CloudAccountView"][] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[list[_Binding]] */
        ApiResponse_list__Binding__: {
            /**
             * Data
             * @description 响应数据
             */
            data?: components["schemas"]["_Binding"][] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ApiResponse[list[str]] */
        ApiResponse_list_str__: {
            /**
             * Data
             * @description 响应数据
             */
            data?: string[] | null;
            /** @description 错误信息 */
            error?: components["schemas"]["ErrorDetail"] | null;
            /**
             * Success
             * @description 请求是否成功
             */
            success: boolean;
            /**
             * Timestamp
             * @description 响应时间戳 (ISO 8601)
             */
            timestamp?: string;
            /**
             * Trace Id
             * @description 请求追踪 ID
             */
            trace_id?: string | null;
        };
        /** ArtifactView */
        ArtifactView: {
            /** Absolute Path */
            absolute_path: string;
            /** Artifact Id */
            artifact_id: string;
            /** Binding Id */
            binding_id: string;
            /** Committed At */
            committed_at: string | null;
            /** Content Hash */
            content_hash: string;
            /** File Id */
            file_id: string;
            /**
             * Playback
             * @enum {string}
             */
            playback: "configured" | "revoked";
            /** Profile Id */
            profile_id: string;
            /** Relative Path */
            relative_path: string;
            /** Revision */
            revision: number;
            /**
             * State
             * @enum {string}
             */
            state: "planned" | "writing" | "committed" | "missing" | "conflict" | "revoked";
        };
        /** AutoSaveCreate */
        AutoSaveCreate: {
            /**
             * Cron
             * @default 0 *\/6 * * *
             */
            cron: string;
            /**
             * Enabled
             * @default false
             */
            enabled: boolean;
            /** Exclude Directories */
            exclude_directories?: string[];
            /** Exclude Extensions */
            exclude_extensions?: string[];
            /** Exclude Regex */
            exclude_regex?: string | null;
            file_filter?: components["schemas"]["FileFilter"];
            /** Filename Template */
            filename_template?: string | null;
            /**
             * Generate Strm
             * @default false
             */
            generate_strm: boolean;
            /**
             * Ignore Extension
             * @default false
             */
            ignore_extension: boolean;
            /** Include Regex */
            include_regex?: string | null;
            /**
             * Kind
             * @constant
             */
            kind: "auto_save";
            /** Name */
            name: string;
            /**
             * Notify
             * @default false
             */
            notify: boolean;
            /** Password */
            password?: string | null;
            /**
             * Source Root Id
             * @default 0
             */
            source_root_id: string;
            target: components["schemas"]["AutomationTarget"];
            /**
             * Timeout Seconds
             * @default 3600
             */
            timeout_seconds: number;
            /**
             * Timezone
             * @default Asia/Shanghai
             */
            timezone: string;
            /** Url */
            url: string;
        };
        /** AutoSaveDefaults */
        AutoSaveDefaults: {
            /**
             * Cron
             * @default 0 19-23 * * *
             */
            cron: string;
            /** Extensions */
            extensions?: string[];
            /**
             * Generate Strm
             * @default true
             */
            generate_strm: boolean;
            /**
             * Ignore Extension
             * @default true
             */
            ignore_extension: boolean;
        };
        /** AutoSaveDefinition */
        AutoSaveDefinition: {
            /**
             * Cron
             * @default 0 *\/6 * * *
             */
            cron: string;
            /**
             * Enabled
             * @default false
             */
            enabled: boolean;
            /** Exclude Directories */
            exclude_directories?: string[];
            /** Exclude Extensions */
            exclude_extensions?: string[];
            /** Exclude Regex */
            exclude_regex?: string | null;
            file_filter?: components["schemas"]["FileFilter"];
            /** Filename Template */
            filename_template?: string | null;
            /**
             * Generate Strm
             * @default false
             */
            generate_strm: boolean;
            /**
             * Ignore Extension
             * @default false
             */
            ignore_extension: boolean;
            /** Include Regex */
            include_regex?: string | null;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "auto_save";
            /** Name */
            name: string;
            /**
             * Notify
             * @default false
             */
            notify: boolean;
            /**
             * Source Root Id
             * @default 0
             */
            source_root_id: string;
            target: components["schemas"]["AutomationTarget"];
            /**
             * Timeout Seconds
             * @default 3600
             */
            timeout_seconds: number;
            /**
             * Timezone
             * @default Asia/Shanghai
             */
            timezone: string;
        };
        /** AutomationTarget */
        AutomationTarget: {
            /** Binding Id */
            binding_id: string;
            /** Root Id */
            root_id: string;
        };
        /** BatchEdit */
        BatchEdit: {
            /** Items */
            items: components["schemas"]["BatchItem"][];
        };
        /** BatchEditResult */
        BatchEditResult: {
            /** Items */
            items: (components["schemas"]["BatchUpdated"] | components["schemas"]["BatchRejected"])[];
        };
        /** BatchItem */
        BatchItem: {
            /** Expected Revision */
            expected_revision: number;
            /** Subscription Id */
            subscription_id: string;
        };
        /** BatchRejected */
        BatchRejected: {
            /** Reason */
            reason: string;
            /**
             * Status
             * @constant
             */
            status: "failed";
            /** Subscription Id */
            subscription_id: string;
        };
        /** BatchRun */
        BatchRun: {
            /**
             * Scope
             * @constant
             */
            scope: "all_active";
        };
        /** BatchRunItem */
        BatchRunItem: {
            /** Child Job Id */
            child_job_id?: string | null;
            /** Observed Revision */
            observed_revision: number;
            /** Reason */
            reason?: string | null;
            /** State */
            state?: ("confirmed" | "failed") | null;
            /** Status */
            status?: ("created" | "reused" | "skipped" | "failed") | null;
            /** Subscription Id */
            subscription_id: string;
        };
        /** BatchRunPage */
        BatchRunPage: {
            /** Items */
            items: components["schemas"]["BatchRunItem"][];
            /** Next Cursor */
            next_cursor: number | null;
        };
        /** BatchUpdated */
        BatchUpdated: {
            /** Revision */
            revision: number;
            /**
             * Status
             * @constant
             */
            status: "updated";
            /** Subscription Id */
            subscription_id: string;
        };
        /** BindingView */
        BindingView: {
            /** Account Hint */
            account_hint?: string | null;
            /** Binding Id */
            binding_id: string;
            /** Credential Revision */
            credential_revision: number;
            /**
             * Provider Id
             * @enum {string}
             */
            provider_id: "pan115" | "quark" | "uc" | "cloud189";
            /** State */
            state: string;
        };
        /** BlockedJob */
        BlockedJob: {
            /** Error Code */
            error_code: string | null;
            /** Job Id */
            job_id: string;
            /**
             * State
             * @enum {string}
             */
            state: "failed" | "partial_success" | "cancelled" | "waiting_review";
        };
        /** Body_upload_channels_api_media_config_tools_channels_import_file_post */
        Body_upload_channels_api_media_config_tools_channels_import_file_post: {
            /** Expected Revision */
            expected_revision: number;
            /**
             * File
             * Format: binary
             */
            file: string;
            /**
             * Mode
             * @default merge
             * @enum {string}
             */
            mode: "merge" | "replace";
            /**
             * Skip Existing
             * @default true
             */
            skip_existing: boolean;
        };
        /** Body_upload_mappings_api_media_config_tools_season_mappings_import_file_post */
        Body_upload_mappings_api_media_config_tools_season_mappings_import_file_post: {
            /** Expected Revision */
            expected_revision: number;
            /**
             * File
             * Format: binary
             */
            file: string;
            /**
             * Mode
             * @default merge
             * @enum {string}
             */
            mode: "merge" | "replace";
        };
        /** BotOrganizationConfig */
        BotOrganizationConfig: {
            /**
             * Action
             * @default organize
             * @enum {string}
             */
            action: "organize" | "generate_strm" | "subscribe_and_organize";
            /**
             * Enabled
             * @default false
             */
            enabled: boolean;
            /**
             * Silent Mode
             * @default false
             */
            silent_mode: boolean;
            target?: components["schemas"]["SubscriptionTarget"] | null;
        };
        /** CanonicalMetadata */
        CanonicalMetadata: {
            /** Countries */
            countries?: string[];
            /** Genre Ids */
            genre_ids?: number[];
            /** Keywords */
            keywords?: string[];
            /** Origin Countries */
            origin_countries?: string[];
            /** Original Language */
            original_language?: string | null;
            /** Original Title */
            original_title?: string | null;
            /** Production Countries */
            production_countries?: string[];
            /** Season Years */
            season_years?: {
                [key: string]: number;
            };
            /** Title */
            title: string;
            /** Tmdb Keywords */
            tmdb_keywords?: components["schemas"]["TmdbKeyword"][];
            /** Year */
            year?: number | null;
        };
        /** CapabilitiesView */
        CapabilitiesView: {
            /** Backend Instance Id */
            backend_instance_id: string | null;
            /** Contract Version */
            contract_version: string;
            /** Enabled */
            enabled: boolean;
            features: components["schemas"]["CapabilityFeatures"];
            /** Limits */
            limits: {
                [key: string]: number;
            };
            /** Owner Key */
            owner_key: string;
            /** Search Sources */
            search_sources: {
                [key: string]: components["schemas"]["FeatureView"];
            };
            /** Source Providers */
            source_providers: string[];
            /**
             * Subscription Backend
             * @enum {string}
             */
            subscription_backend: "mediahelp" | "native";
            /** Target Bindings */
            target_bindings: components["schemas"]["BindingView"][];
        };
        /** CapabilityFeatures */
        CapabilityFeatures: {
            acquisition: components["schemas"]["AcquisitionFeatures"];
            automations: components["schemas"]["FeatureView"];
            directory_scan: components["schemas"]["FeatureView"];
            life_events: components["schemas"]["FeatureView"];
            maintenance: components["schemas"]["FeatureView"];
            notifications: components["schemas"]["NotificationFeatureView"];
            organization: components["schemas"]["FeatureView"];
            playback: components["schemas"]["FeatureView"];
            share_playback: components["schemas"]["FeatureView"];
            strm: components["schemas"]["FeatureView"];
            strm_conversion: components["schemas"]["FeatureView"];
            strm_modes: components["schemas"]["StrmModeFeatures"];
            subscriptions: components["schemas"]["FeatureView"];
            tasks: components["schemas"]["FeatureView"];
            telegram_commands: components["schemas"]["FeatureView"];
        };
        /** CatalogCountry */
        CatalogCountry: {
            /** Iso 3166 1 */
            iso_3166_1?: string | null;
            /** Name */
            name?: string | null;
        } & {
            [key: string]: unknown;
        };
        /** CatalogEpisode */
        CatalogEpisode: {
            /** Air Date */
            air_date: string | null;
            /** Episode Number */
            episode_number: number;
            /** Name */
            name: string | null;
            /** Overview */
            overview: string | null;
        };
        /** CatalogGenre */
        CatalogGenre: {
            /** Id */
            id?: number | null;
            /** Name */
            name?: string | null;
        } & {
            [key: string]: unknown;
        };
        /** CatalogSeason */
        CatalogSeason: {
            /** Air Date */
            air_date?: string | null;
            /** Episodes */
            episodes: components["schemas"]["CatalogEpisode"][];
            /** Name */
            name: string | null;
            /** Season Number */
            season_number: number;
            /** Tmdb Id */
            tmdb_id: number;
        };
        /** CatalogSeasonSummary */
        CatalogSeasonSummary: {
            /** Air Date */
            air_date?: string | null;
            /** Episode Count */
            episode_count?: number | null;
            /** Id */
            id?: number | null;
            /** Name */
            name?: string | null;
            /** Overview */
            overview?: string | null;
            /** Poster Path */
            poster_path?: string | null;
            /** Season Number */
            season_number?: number | null;
        } & {
            [key: string]: unknown;
        };
        /** CatalogTitle */
        CatalogTitle: {
            /** Aliases */
            aliases?: string[] | null;
            /** Alternative Titles */
            alternative_titles?: {
                [key: string]: unknown;
            } | null;
            /** Backdrop Path */
            backdrop_path?: string | null;
            /**
             * Backdrop Url
             * @description backdrop_path, served the same way as poster_url
             */
            backdrop_url?: string | null;
            /** First Air Date */
            first_air_date?: string | null;
            /** Genre Ids */
            genre_ids?: number[] | null;
            /** Genres */
            genres?: components["schemas"]["CatalogGenre"][] | null;
            /** Id */
            id: number;
            /** In Production */
            in_production?: boolean | null;
            /** Keywords */
            keywords?: {
                [key: string]: unknown;
            } | null;
            /**
             * Media Type
             * @enum {string}
             */
            media_type: "movie" | "tv";
            /** Name */
            name?: string | null;
            /** Number Of Episodes */
            number_of_episodes?: number | null;
            /** Origin Country */
            origin_country?: string[] | null;
            /** Original Language */
            original_language?: string | null;
            /** Original Name */
            original_name?: string | null;
            /** Original Title */
            original_title?: string | null;
            /** Overview */
            overview?: string | null;
            /** Poster Path */
            poster_path?: string | null;
            /**
             * Poster Url
             * @description poster_path served as a local /poster_cache/ URL, or the TMDB image URL when the cache is unavailable
             */
            poster_url?: string | null;
            /** Production Countries */
            production_countries?: components["schemas"]["CatalogCountry"][] | null;
            /** Release Date */
            release_date?: string | null;
            /** Seasons */
            seasons?: components["schemas"]["CatalogSeasonSummary"][] | null;
            /** Status */
            status?: string | null;
            /** Title */
            title?: string | null;
            /** Translations */
            translations?: {
                [key: string]: unknown;
            } | null;
            /** Vote Average */
            vote_average?: number | null;
        };
        /** Channel */
        Channel: {
            /**
             * Access
             * @default public
             * @enum {string}
             */
            access: "public" | "private";
            /** Channel Id */
            channel_id: string;
            /** Cloud Tags */
            cloud_tags?: string[];
            /**
             * Enabled
             * @default true
             */
            enabled: boolean;
            /**
             * Name
             * @default
             */
            name: string;
            /**
             * Priority
             * @default 0
             */
            priority: number;
        };
        /** ChannelDocument */
        ChannelDocument: {
            /** Channels */
            channels: components["schemas"]["ChannelRecord"][];
            /** Exported At */
            exported_at?: string | null;
            /** Exported By */
            exported_by?: string | null;
            /**
             * Version
             * @default 2.0
             * @constant
             */
            version: "2.0";
        };
        /** ChannelImport */
        ChannelImport: {
            document: components["schemas"]["ChannelDocument"];
            /** Expected Revision */
            expected_revision: number;
            /**
             * Mode
             * @default merge
             * @enum {string}
             */
            mode: "merge" | "replace";
            /**
             * Skip Existing
             * @default true
             */
            skip_existing: boolean;
        };
        /** ChannelRecord */
        ChannelRecord: {
            /** Cloud Tags */
            cloud_tags?: string[];
            /**
             * Enable
             * @default true
             */
            enable: boolean;
            /** Id */
            id: string;
            /**
             * Is Private
             * @default false
             */
            is_private: boolean;
            /** Name */
            name: string;
            /** Sort Order */
            sort_order?: number | null;
        };
        /** CleanupPreview */
        CleanupPreview: {
            /** Snapshot Id */
            snapshot_id: string;
        };
        /** CleanupRequest */
        CleanupRequest: {
            /** Cloud */
            cloud?: boolean | null;
            /** Expected Revision */
            expected_revision: number;
            /** Strm */
            strm?: boolean | null;
        };
        /** CleanupResult */
        CleanupResult: {
            /** Deleted Count */
            deleted_count: number;
        };
        /** Cleared */
        Cleared: {
            /** Deleted */
            deleted: number;
        };
        /** Cloud189Grant */
        Cloud189Grant: {
            /** Base Url */
            base_url?: string | null;
            /** Binding Id */
            binding_id: string;
            /** File Ids */
            file_ids: string[];
            /** Manifest Digest */
            manifest_digest: string;
            /** Output Root */
            output_root?: string | null;
            /** Password */
            password?: string | null;
            /** Url */
            url: string;
        };
        /** Cloud189Input */
        Cloud189Input: {
            /** Binding Id */
            binding_id: string;
            /** Password */
            password?: string | null;
            /** Url */
            url: string;
        };
        /** Cloud189Leaf */
        Cloud189Leaf: {
            /** Id */
            id: string;
            /** Md5 */
            md5: string;
            /** Parent Id */
            parent_id: string;
            /** Relative Path */
            relative_path: string;
            /** Size */
            size: number;
        };
        /** Cloud189Manifest */
        Cloud189Manifest: {
            /** Entries */
            entries: components["schemas"]["Cloud189Leaf"][];
            /** Manifest Digest */
            manifest_digest: string;
            /** Share Id */
            share_id: string;
        };
        /**
         * CloudAccountCreate
         * @description No credential fields: the identity is probed with the provider's single credential source.
         */
        CloudAccountCreate: {
            /** Name */
            name: string;
            /**
             * Provider Id
             * @enum {string}
             */
            provider_id: "pan115" | "quark" | "uc" | "cloud189";
        };
        /** CloudAccountPatch */
        CloudAccountPatch: {
            /** Default Root Id */
            default_root_id?: string | null;
            /** Enabled */
            enabled?: boolean | null;
            /** Expected Revision */
            expected_revision: number;
            /** Name */
            name?: string | null;
        };
        /** CloudAccountUsageItem */
        CloudAccountUsageItem: {
            /** Id */
            id: string;
            /** Kind */
            kind: string;
            /** Name */
            name: string;
        };
        /** CloudAccountUsageView */
        CloudAccountUsageView: {
            /** Items */
            items: components["schemas"]["CloudAccountUsageItem"][];
        };
        /** CloudAccountView */
        CloudAccountView: {
            /** Binding Id */
            binding_id: string;
            /** Credential Revision */
            credential_revision: number;
            /**
             * Credential Source
             * @description settings:CLOUD115_COOKIE for 115, netdisk:<provider> for the Rapid credential store
             */
            credential_source: string;
            /** Default Root Id */
            default_root_id: string;
            /** Enabled */
            enabled: boolean;
            /** Is Default */
            is_default: boolean;
            /** Name */
            name: string;
            /**
             * Provider Id
             * @enum {string}
             */
            provider_id: "pan115" | "quark" | "uc" | "cloud189";
            /** Revision */
            revision: number;
            /** State */
            state: string;
        };
        /** CommandHistoryItem */
        CommandHistoryItem: {
            /** Command */
            command: string;
            /** Duration Ms */
            duration_ms: number | null;
            /** Error Code */
            error_code: string | null;
            /** Finished At */
            finished_at: string | null;
            /** Job Id */
            job_id: string;
            /** Resolution */
            resolution: string | null;
            /** Response Received */
            response_received: string | null;
            /** Sent Message Id */
            sent_message_id: number | null;
            /** Started At */
            started_at: string | null;
            /** State */
            state: string;
        };
        /** CommandPage[CommandHistoryItem] */
        CommandPage_CommandHistoryItem_: {
            /** Items */
            items: components["schemas"]["CommandHistoryItem"][];
            /** Next Cursor */
            next_cursor: string | null;
            /** Total */
            total: number;
        };
        /** CommandPage[TelegramCommandView] */
        CommandPage_TelegramCommandView_: {
            /** Items */
            items: components["schemas"]["TelegramCommandView"][];
            /** Next Cursor */
            next_cursor: string | null;
            /** Total */
            total: number;
        };
        /** ConfigPatch */
        ConfigPatch: {
            /** Expected Revision */
            expected_revision: number;
            /** Patch */
            patch: {
                [key: string]: unknown;
            };
        };
        /** ConfigView */
        ConfigView: {
            /** Revision */
            revision: number;
            /** Secret Status */
            secret_status: {
                [key: string]: boolean;
            };
            values: components["schemas"]["MediaConfig"];
            /** Warnings */
            warnings?: components["schemas"]["SearchSourceWarning"][];
        };
        /** Confirm */
        Confirm: {
            /** Digest */
            digest: string;
            /** Preview Id */
            preview_id: string;
        };
        /** ConfirmDirectoryPreview */
        ConfirmDirectoryPreview: {
            /** Digest */
            digest: string;
            /** Expected Revision */
            expected_revision: number;
        };
        /** ContextView */
        ContextView: {
            /** Actor Key */
            actor_key: string;
            /** Backend Instance Id */
            backend_instance_id: string;
            /** Origin */
            origin: string;
            /** Owner Key */
            owner_key: string;
            /** Parent Span Id */
            parent_span_id?: string | null;
            /** Parent Trace Id */
            parent_trace_id?: string | null;
            /** Request Id */
            request_id: string;
            /** Trace Id */
            trace_id: string;
        };
        /** ConversionCleanupRequest */
        ConversionCleanupRequest: {
            /**
             * Max Age Hours
             * @description Remove finished conversion records older than this many hours
             * @default 24
             */
            max_age_hours: number;
        };
        /** ConversionPreview */
        ConversionPreview: {
            /** Converted Url */
            converted_url: string;
            /** Original Url */
            original_url: string;
        };
        /** ConvertTaskResponse */
        ConvertTaskResponse: {
            /** Completed At */
            completed_at?: number | null;
            /** Created At */
            created_at: number;
            /** Current Step */
            current_step: string;
            /** Elapsed Time */
            elapsed_time: number;
            /** Error */
            error?: string | null;
            /** Processed Files */
            processed_files: number;
            /** Progress */
            progress: number;
            /** Result */
            result?: {
                [key: string]: unknown;
            } | null;
            /** Started At */
            started_at?: number | null;
            /** Status */
            status: string;
            /** Task Id */
            task_id: string;
            /** Total Files */
            total_files: number;
        };
        /** CreateConvertTaskRequest */
        CreateConvertTaskRequest: {
            /**
             * Max Threads
             * @default 10
             */
            max_threads: number;
            /** Param Mappings */
            param_mappings?: components["schemas"]["ParamMapping"][];
            /** Scan Dir */
            scan_dir: string;
            url_replace?: components["schemas"]["UrlReplace"] | null;
        };
        /** CreateResult */
        CreateResult: {
            initial_job: components["schemas"]["ReceiptView"] | null;
            subscription: components["schemas"]["SubscriptionView"];
        };
        /** CursorTasks[TaskCenterMediaJob] */
        CursorTasks_TaskCenterMediaJob_: {
            /**
             * Available
             * @constant
             */
            available: true;
            /** Items */
            items: components["schemas"]["TaskCenterMediaJob"][];
            /** Next Cursor */
            next_cursor: string | null;
            /**
             * Pagination
             * @constant
             */
            pagination: "cursor";
            /** Total */
            total: number | null;
        };
        /** CursorTasks[TaskCenterRapidTask] */
        CursorTasks_TaskCenterRapidTask_: {
            /**
             * Available
             * @constant
             */
            available: true;
            /** Items */
            items: components["schemas"]["TaskCenterRapidTask"][];
            /** Next Cursor */
            next_cursor: string | null;
            /**
             * Pagination
             * @constant
             */
            pagination: "cursor";
            /** Total */
            total: number | null;
        };
        /** CursorView */
        CursorView: {
            /** Id */
            id: number;
            /** Time */
            time: number;
        };
        /** DedupCancelReceipt */
        DedupCancelReceipt: {
            /**
             * Cancelled
             * @constant
             */
            cancelled: true;
            /**
             * Engine
             * @constant
             */
            engine: "dedup";
            /** Task Id */
            task_id: string;
        };
        /** DedupTasks */
        DedupTasks: {
            /**
             * Available
             * @constant
             */
            available: true;
            /** Items */
            items: components["schemas"]["TaskCenterDedupTask"][];
            /** Next Cursor */
            next_cursor: string | null;
            /**
             * Pagination
             * @constant
             */
            pagination: "offset";
            /** Total */
            total: number | null;
        };
        /** DefinitionCounts */
        DefinitionCounts: {
            /** Enabled */
            enabled: number;
            /** Total */
            total: number;
        };
        /** DefinitionSummary */
        DefinitionSummary: {
            auto_transfer: components["schemas"]["ExternalDefinitionCounts"];
            scheduled_organization: components["schemas"]["ExternalDefinitionCounts"];
            strm_profile: components["schemas"]["DefinitionCounts"];
            subscription: components["schemas"]["DefinitionCounts"];
            telegram_command: components["schemas"]["DefinitionCounts"];
        };
        /** DefinitionUpdate */
        DefinitionUpdate: {
            /** Expected Revision */
            expected_revision: number;
            /** Patch */
            patch?: {
                [key: string]: unknown;
            };
            source?: components["schemas"]["ShareSource"] | null;
        };
        /** DeliveryPartView */
        DeliveryPartView: {
            /** Channel */
            channel: string;
            /** Code */
            code?: string | null;
            /** Message Id */
            message_id?: string | number | null;
            /** Part Id */
            part_id: string;
            /** Retryable */
            retryable: boolean;
            /** State */
            state: string;
        };
        /** DeliveryReceipt */
        DeliveryReceipt: {
            /** Event Id */
            event_id: string;
            /** Revision */
            revision: number;
            /** State */
            state: string;
        };
        /** DeliverySummary */
        DeliverySummary: {
            /** Actions */
            actions: {
                [key: string]: boolean;
            };
            /** Counts */
            counts: {
                [key: string]: number;
            };
            /** Event Id */
            event_id: string;
            /** Revision */
            revision: number;
            /**
             * State
             * @enum {string}
             */
            state: "pending" | "dispatching" | "sent" | "partial_success" | "unknown" | "failed" | "skipped";
        };
        /** DeliveryView */
        DeliveryView: {
            /** Actions */
            actions: {
                [key: string]: boolean;
            };
            /** Attempt Count */
            attempt_count: number;
            /** Channels */
            channels: string[];
            /** Counts */
            counts: {
                [key: string]: number;
            };
            /** Created At */
            created_at: string;
            /** Error */
            error: {
                [key: string]: string;
            } | null;
            /** Event Id */
            event_id: string;
            /** Job Id */
            job_id: string | null;
            /** Kind */
            kind: string;
            /** Parts */
            parts: components["schemas"]["DeliveryPartView"][];
            /** Revision */
            revision: number;
            /** Source Event Id */
            source_event_id: number;
            /**
             * State
             * @enum {string}
             */
            state: "pending" | "dispatching" | "sent" | "partial_success" | "unknown" | "failed" | "skipped";
            /** Subscription Id */
            subscription_id: string | null;
        };
        /** Dian115Config */
        Dian115Config: {
            /**
             * Access Mode
             * @default auto
             * @enum {string}
             */
            access_mode: "auto" | "web" | "telegram_bot" | "api";
            /**
             * Base Url
             * @default https://m.dian115.com
             */
            base_url: string;
            /** Bot Username */
            bot_username?: string | null;
            /** Credential Ref */
            credential_ref?: string | null;
            /** Sdk Binding Ref */
            sdk_binding_ref?: string | null;
            unlock?: components["schemas"]["UnlockBudget"];
        };
        /** DictionaryEntry */
        DictionaryEntry: {
            /** Label */
            label: string;
            /** Value */
            value: string | number;
        };
        /** DictionaryView */
        DictionaryView: {
            /** Items */
            items: components["schemas"]["DictionaryEntry"][];
        };
        /** Directories */
        Directories: {
            /** Current Path */
            current_path: string;
            /** Directories */
            directories: components["schemas"]["DirectoryEntry"][];
            /** Parent Path */
            parent_path: string | null;
        };
        /** DirectoryChangeView */
        DirectoryChangeView: {
            after: components["schemas"]["DirectoryEntryView"] | null;
            before: components["schemas"]["DirectoryEntryView"] | null;
        };
        /** DirectoryEntry */
        DirectoryEntry: {
            /** Name */
            name: string;
            /** Path */
            path: string;
        };
        /** DirectoryEntryView */
        DirectoryEntryView: {
            /** Binding Id */
            binding_id: string;
            /** File Id */
            file_id?: string | null;
            /** Is Dir */
            is_dir: boolean;
            /** Modified At Ms */
            modified_at_ms?: number | null;
            /** Name */
            name: string;
            /** Parent Id */
            parent_id: string;
            /** Sha1 */
            sha1?: string | null;
            /** Size */
            size?: number | null;
        };
        /** DirectoryPreviewRequest */
        DirectoryPreviewRequest: {
            /** Binding Id */
            binding_id: string;
            /** File Ids */
            file_ids?: string[];
            /** Name */
            name?: string | null;
            /**
             * Operation
             * @enum {string}
             */
            operation: "mkdir" | "rename" | "move" | "copy" | "delete";
            /**
             * Recursive
             * @default false
             */
            recursive: boolean;
            /** Target Binding Id */
            target_binding_id?: string | null;
            /** Target Parent Id */
            target_parent_id?: string | null;
        };
        /** DirectoryPreviewView */
        DirectoryPreviewView: {
            /** Actions */
            actions: components["schemas"]["DirectoryChangeView"][];
            /** Binding Id */
            binding_id: string;
            /** Digest */
            digest: string;
            /** Expires At Ms */
            expires_at_ms: number;
            /**
             * Operation
             * @enum {string}
             */
            operation: "mkdir" | "rename" | "move" | "copy" | "delete";
            /** Preview Job Id */
            preview_job_id: string;
            /** Revision */
            revision: number;
            /** Source Tree */
            source_tree: components["schemas"]["DirectoryEntryView"][];
        };
        /** DirectoryRuleSource */
        "DirectoryRuleSource-Input": {
            /** Directories */
            directories: components["schemas"]["SourceDirectory-Input"][];
            /** Export Time */
            export_time: string;
            /** Rules Digest */
            rules_digest: string;
        };
        /** DirectoryRuleSource */
        "DirectoryRuleSource-Output": {
            /** Directories */
            directories: components["schemas"]["SourceDirectory-Output"][];
            /** Export Time */
            export_time: string;
            /** Rules Digest */
            rules_digest: string;
        };
        /** EmbyDeletionReconcileView */
        EmbyDeletionReconcileView: {
            /** Attempt No */
            attempt_no: number;
            /**
             * Created
             * @constant
             */
            created: false;
            /** Job Id */
            job_id: string;
            /** Revision */
            revision: number;
            /**
             * State
             * @constant
             */
            state: "reconciling";
        };
        /** EmbyItemSyncView */
        EmbyItemSyncView: {
            /** Observed */
            observed: number;
            /** Scanned */
            scanned: number;
            /** Server Id */
            server_id: string;
        };
        /**
         * EmbyServerSettings
         * @description Behaviour settings only; the address and API key come from EMBY_BASE_URL / EMBY_API_KEY.
         */
        EmbyServerSettings: {
            /** Aggregate Seconds */
            aggregate_seconds?: number | null;
            /** Delete Cloud */
            delete_cloud?: boolean | null;
            /** Delete Strm */
            delete_strm?: boolean | null;
            /** Enabled */
            enabled?: boolean | null;
            /** Events */
            events?: ("library.new" | "playback.start" | "playback.stop" | "playback.pause" | "item.rate" | "user.authenticated" | "user.authenticationfailed")[] | null;
            /**
             * Expected Revision
             * @description Current revision; 0 before the settings were first saved
             */
            expected_revision: number;
            /** Name */
            name?: string | null;
            /** Notifications */
            notifications?: boolean | null;
            /** Proxy Port */
            proxy_port?: number | null;
        };
        /** EmbyServerView */
        EmbyServerView: {
            /** Aggregate Seconds */
            aggregate_seconds: number;
            /**
             * Configured
             * @description Whether the integration settings contain both an Emby address and API key
             */
            configured: boolean;
            /** Delete Cloud */
            delete_cloud: boolean;
            /** Delete Strm */
            delete_strm: boolean;
            /** Enabled */
            enabled: boolean;
            /** Events */
            events: ("library.new" | "playback.start" | "playback.stop" | "playback.pause" | "item.rate" | "user.authenticated" | "user.authenticationfailed")[];
            /** Name */
            name: string;
            /** Notifications */
            notifications: boolean;
            /** Proxy Port */
            proxy_port?: number | null;
            /**
             * Proxy Running
             * @default false
             */
            proxy_running: boolean;
            /**
             * Restart Required
             * @default false
             */
            restart_required: boolean;
            /** Revision */
            revision: number;
            /**
             * Server Id
             * @description Emby-reported server ID the settings are bound to; null before the first save
             */
            server_id: string | null;
            /**
             * Url
             * @description EMBY_BASE_URL from the integration settings, read-only
             */
            url: string;
        };
        /** Episode */
        Episode: {
            /** Episode */
            episode: number;
            /** Season */
            season: number;
        };
        /** EpisodeMapping */
        EpisodeMapping: {
            /** Resource Episodes Range */
            resource_episodes_range: number[];
            /** Resource Season */
            resource_season: number;
            /** Tmdb Episodes Range */
            tmdb_episodes_range: number[];
            /** Tmdb Season */
            tmdb_season: number;
        };
        /**
         * ErrorDetail
         * @description 错误详情模型。
         *
         *     Attributes:
         *         code: 错误码，大写下划线格式 (e.g., VALIDATION_ERROR)
         *         message: 人类可读的错误消息
         *         details: 额外错误信息，如字段级验证错误
         */
        ErrorDetail: {
            /**
             * Code
             * @description 错误码，大写下划线格式
             */
            code: string;
            /**
             * Details
             * @description 额外错误信息
             */
            details?: {
                [key: string]: unknown;
            } | null;
            /**
             * Message
             * @description 错误消息
             */
            message: string;
        };
        /** EventView */
        EventView: {
            /** Actor Key */
            actor_key: string;
            /** Attempt No */
            attempt_no: number | null;
            /** Backend Instance Id */
            backend_instance_id: string;
            /** Code */
            code: string | null;
            /** Created At */
            created_at: string;
            /** Event Id */
            event_id: number;
            /** Event Type */
            event_type: string;
            /** Job Id */
            job_id: string | null;
            /**
             * Level
             * @enum {string}
             */
            level: "INFO" | "WARNING" | "ERROR";
            /** Operation Key */
            operation_key: string | null;
            /** Origin */
            origin: string;
            /** Owner Key */
            owner_key: string;
            /** Payload */
            payload: {
                [key: string]: unknown;
            };
            /** Request Id */
            request_id: string;
            /** Step Key */
            step_key: string | null;
            /** Subscription Id */
            subscription_id: string | null;
            /** Trace Id */
            trace_id: string;
        };
        /** ExecutePlan */
        ExecutePlan: {
            /** Digest */
            digest: string;
            /** Expected Revision */
            expected_revision: number;
        };
        /** ExportView */
        ExportView: {
            /** Document */
            document: components["schemas"]["NativeOrganizationDocument-Output"] | components["schemas"]["LegacyOrganizationDocument-Output"];
            /** Revision */
            revision: number;
        };
        /** ExternalDefinitionCounts */
        ExternalDefinitionCounts: {
            /** Available */
            available: boolean;
            counts?: components["schemas"]["DefinitionCounts"] | null;
        };
        /** FeatureView */
        FeatureView: {
            /** Actions */
            actions?: string[];
            /** Available */
            available: boolean;
            /** Reason */
            reason?: string | null;
        };
        /** FileFilter */
        FileFilter: {
            /** Extensions */
            extensions?: string[] | null;
            /** Max Bytes */
            max_bytes?: number | null;
            /** Min Bytes */
            min_bytes?: number | null;
        };
        /** FileRef */
        FileRef: {
            /** Binding Id */
            binding_id: string;
            /** File Id */
            file_id: string;
            /** Sha1 */
            sha1?: string | null;
            /** Size */
            size?: number | null;
        };
        /** Generation */
        Generation: {
            /** Custom Template */
            custom_template?: string | null;
            /** Custom Title */
            custom_title?: string | null;
            /** Filenames */
            filenames: string[];
            metadata?: components["schemas"]["RenameMetadata"] | null;
            /** Template Name */
            template_name?: string | null;
        };
        /** GenerationResult */
        GenerationResult: {
            /** Failed Count */
            failed_count: number;
            /** Items */
            items: components["schemas"]["NameRecord"][];
            /** Success Count */
            success_count: number;
        };
        /** GrantInput */
        GrantInput: {
            /** Analysis Id */
            analysis_id: string;
            /** Base Url */
            base_url?: string | null;
            /** Binding Id */
            binding_id: string;
            /** Entry Keys */
            entry_keys: string[];
            /** Expected Revision */
            expected_revision: number;
            /** Mode */
            mode?: ("raw" | "tmdb") | null;
            /** Output Root */
            output_root?: string | null;
            /** Target Root Id */
            target_root_id?: string | null;
        };
        /** GrantList */
        GrantList: {
            /** Items */
            items: components["schemas"]["GrantView"][];
        };
        /** GrantView */
        GrantView: {
            /** Binding Id */
            binding_id: string;
            /** Created At Ms */
            created_at_ms: number;
            /** Relative Path */
            relative_path: string;
            /** Revoked At Ms */
            revoked_at_ms: number | null;
            /** Source Id */
            source_id: string;
        };
        /** HTTPValidationError */
        HTTPValidationError: {
            /** Detail */
            detail?: components["schemas"]["ValidationError"][];
        };
        /** HealthView */
        HealthView: {
            /** Backend Instance Id */
            backend_instance_id: string | null;
            /** Backend Ready */
            backend_ready: boolean;
            /** Backend Reason */
            backend_reason: string | null;
            /** Db */
            db: string;
            /** Emby Sync */
            emby_sync?: {
                [key: string]: unknown;
            };
            /**
             * Event Cursor
             * @description Largest event_id committed before this response was read; pass it as after_event_id to /api/media/events.
             */
            event_cursor: number;
            /** Job Counts */
            job_counts: {
                [key: string]: number;
            };
            /** Last Finished At */
            last_finished_at: string | null;
            /** Oldest Queued At */
            oldest_queued_at: string | null;
            /** Outbox */
            outbox: {
                [key: string]: number;
            };
            /** Pending Unknown Count */
            pending_unknown_count: number;
            /** Queue Paused */
            queue_paused: boolean;
            /** Queue Revision */
            queue_revision: number;
            /** Recent History */
            recent_history: components["schemas"]["QueueHistoryEntry"][];
            /** Scheduler */
            scheduler: {
                [key: string]: unknown;
            };
            /** Scheduler Idle Seconds */
            scheduler_idle_seconds: number | null;
            /** Scheduler Last Tick At */
            scheduler_last_tick_at: string | null;
            /** Scheduler Paused */
            scheduler_paused: boolean;
            /** Stale Lease Count */
            stale_lease_count: number;
            /** Subscription Backend */
            subscription_backend: string;
            worker: components["schemas"]["WorkerHealth"];
        };
        /** HistoryPage */
        HistoryPage: {
            /** Items */
            items: components["schemas"]["HistoryRecord"][];
            /** Next Cursor */
            next_cursor: number | null;
            /** Total */
            total: number;
        };
        /** HistoryRecord */
        HistoryRecord: {
            /** Episode */
            episode: number | null;
            /** Id */
            id: number;
            /** Media Type */
            media_type: string;
            /** Original */
            original: string;
            /** Renamed */
            renamed: string;
            /** Season */
            season: number | null;
            /** Timestamp */
            timestamp: number;
            /** Title */
            title: string | null;
        };
        /** ImportBody */
        ImportBody: {
            /** Document */
            document: components["schemas"]["NativeOrganizationDocument-Input"] | components["schemas"]["LegacyOrganizationDocument-Input"];
            /** Expected Revision */
            expected_revision: number;
        };
        /** ImportCommit */
        ImportCommit: {
            /** Digest */
            digest: string;
            /** Expected Revision */
            expected_revision: number;
        };
        /** ImportDefinition */
        ImportDefinition: {
            /** External Id */
            external_id: string;
            /** Field Report */
            field_report: {
                [key: string]: components["schemas"]["ImportFieldResult"];
            };
            /**
             * Kind
             * @enum {string}
             */
            kind: "subscription" | "strm_profile";
            /** Manual Source Count */
            manual_source_count: number;
            /** Original Enabled */
            original_enabled?: boolean | null;
            /** Schedule Report */
            schedule_report?: {
                [key: string]: unknown;
            } | null;
            /** Validation Budget */
            validation_budget?: {
                [key: string]: unknown;
            } | null;
        };
        /** ImportFieldIssue */
        ImportFieldIssue: {
            /** Code */
            code: string;
            /** Count */
            count: number;
            /**
             * Status
             * @enum {string}
             */
            status: "requires_review" | "not_applicable";
        };
        /** ImportFieldResult */
        ImportFieldResult: {
            /** Aliases */
            aliases?: {
                [key: string]: string[];
            } | null;
            /** Code */
            code?: string | null;
            counts?: components["schemas"]["ImportSourceCounts"] | null;
            /** Issues */
            issues?: components["schemas"]["ImportFieldIssue"][] | null;
            /** Original */
            original?: boolean | number | string | null;
            /**
             * Status
             * @enum {string}
             */
            status: "converted" | "requires_review" | "not_applicable";
            /** Target */
            target: string | null;
            /** Value */
            value?: string | number | boolean | unknown[] | {
                [key: string]: unknown;
            } | null;
        };
        /** ImportMapping */
        ImportMapping: {
            /** Entity Kind */
            entity_kind: string;
            /** External Id */
            external_id: string;
            /** Local Id */
            local_id: string;
        };
        /** ImportPreviewView */
        ImportPreviewView: {
            /** Can Import */
            can_import: number;
            /** Config Revision */
            config_revision: number;
            /** Conflicts */
            conflicts: {
                [key: string]: unknown;
            }[];
            /** Definitions */
            definitions: components["schemas"]["ImportDefinition"][];
            /** Digest */
            digest: string;
            /** Expires At */
            expires_at: string;
            /** Import Id */
            import_id: string;
            /** Mappings */
            mappings: components["schemas"]["ImportMapping"][];
            /** Revision */
            revision: number;
            /** Source Instance Id */
            source_instance_id: string;
            /** State */
            state: string;
            /** Warnings */
            warnings: {
                [key: string]: unknown;
            }[];
        };
        /** ImportReport */
        ImportReport: {
            /** Converted Fields */
            converted_fields: string[];
            /**
             * Format
             * @enum {string}
             */
            format: "subnotifyhub_organization" | "mediahelp_tmdb_directory";
            /** Rules */
            rules: number;
            /** Warnings */
            warnings: components["schemas"]["ImportWarning"][];
        };
        /** ImportResult */
        ImportResult: {
            /** Added */
            added: (string | number)[];
            /** Revision */
            revision: number;
            /** Skipped */
            skipped: (string | number)[];
            /** Total */
            total: number;
            /** Updated */
            updated: (string | number)[];
        };
        /** ImportSourceCounts */
        ImportSourceCounts: {
            /** Requires Rebind */
            requires_rebind: number;
            /** Total */
            total: number;
            /** Unchecked */
            unchecked: number;
        };
        /** ImportView */
        ImportView: {
            organization: components["schemas"]["OrganizationConfig-Output"];
            report: components["schemas"]["ImportReport"];
            /** Revision */
            revision: number;
        };
        /** ImportWarning */
        ImportWarning: {
            /**
             * Code
             * @constant
             */
            code: "TEMPLATE_REQUIRES_REVIEW";
            /** Directory */
            directory: string;
            /** Field */
            field: string;
        };
        /** JobEffects */
        JobEffects: {
            /** Committed Artifacts */
            committed_artifacts: number;
            /** Unknown Operations */
            unknown_operations: number;
            /** Verified Files */
            verified_files: number;
        };
        /** JobPostprocess */
        JobPostprocess: {
            /** Emby Refresh */
            emby_refresh: components["schemas"]["DeliverySummary"][];
            /** Notify */
            notify: components["schemas"]["DeliverySummary"][];
        };
        /** JobView */
        JobView: {
            /** Actions */
            actions: {
                [key: string]: boolean;
            };
            /** Active Duration Ms */
            active_duration_ms: number;
            /** Attempt No */
            attempt_no: number;
            /** Attempts */
            attempts?: {
                [key: string]: unknown;
            }[];
            /** Available At */
            available_at: string;
            /**
             * Cancel Requested At
             * @description When cancellation was requested; a job waiting for review keeps it while it waits, and cancels once the review settles
             */
            cancel_requested_at: string | null;
            context: components["schemas"]["ContextView"];
            /** Created At */
            created_at: string;
            effects: components["schemas"]["JobEffects"];
            /** Error */
            error: {
                [key: string]: unknown;
            } | null;
            /** Finished At */
            finished_at: string | null;
            /** Job Id */
            job_id: string;
            /** Kind */
            kind: string;
            /** Parent Job Id */
            parent_job_id: string | null;
            postprocess: components["schemas"]["JobPostprocess"];
            /** Priority */
            priority: number;
            /** Progress */
            progress?: {
                [key: string]: unknown;
            } | null;
            /** Queue Position */
            queue_position?: number | null;
            /** Result */
            result: {
                [key: string]: unknown;
            } | null;
            /** Revision */
            revision: number;
            /** Started At */
            started_at: string | null;
            /** State */
            state: string;
            /** Steps */
            steps?: {
                [key: string]: unknown;
            }[];
            /** Subject Ref */
            subject_ref: string;
            /** Task Name */
            task_name: string;
            /** Task Type */
            task_type: string;
            /** Timeout Seconds */
            timeout_seconds: number;
            /** Updated At */
            updated_at: string;
            /** Wall Duration Ms */
            wall_duration_ms: number;
        };
        /** JobsConfig */
        JobsConfig: {
            /**
             * Default Timeout Seconds
             * @default 3600
             */
            default_timeout_seconds: number;
            /** Timeout Seconds By Kind */
            timeout_seconds_by_kind?: {
                [key: string]: number;
            };
        };
        /** LatestShareView */
        LatestShareView: {
            analysis: components["schemas"]["ShareAnalysisView"] | null;
            /** Organization */
            organization: {
                [key: string]: unknown;
            } | null;
            /** Strm */
            strm: {
                [key: string]: unknown;
            } | null;
        };
        /** LegacyDirectory */
        "LegacyDirectory-Input": {
            /** Conditions */
            conditions?: {
                [key: string]: string;
            };
            /** Max File Size Gb */
            max_file_size_gb?: number | null;
            /** Media Types */
            media_types: ("movie" | "tv")[];
            /** Min File Size Gb */
            min_file_size_gb?: number | null;
            /** Path */
            path: string;
            /** Priority */
            priority: number;
            /** Rename Template */
            rename_template?: string | null;
            /** Rename Templates */
            rename_templates?: {
                [key: string]: string | null;
            } | null;
            /**
             * Title Style
             * @default simple
             */
            title_style: string;
        };
        "LegacyDirectory-Output": {
            [key: string]: unknown;
        };
        /** LegacyExport */
        LegacyExport: {
            /** Binding Mapping */
            binding_mapping?: {
                [key: string]: string;
            };
            /** Legacy Artifacts */
            legacy_artifacts?: {
                [key: string]: unknown;
            }[];
            /** Legacy Playback */
            legacy_playback?: {
                [key: string]: unknown;
            };
            /** Native Base Url */
            native_base_url?: string | null;
            /** Search Config */
            search_config?: {
                [key: string]: unknown;
            };
            /** Secret Bindings */
            secret_bindings?: {
                [key: string]: unknown;
            };
            /** Source Instance Id */
            source_instance_id: string;
            /** Source Timezone */
            source_timezone?: string | null;
            /** Strm Profiles */
            strm_profiles?: {
                [key: string]: unknown;
            }[];
            /** Subscriptions */
            subscriptions?: {
                [key: string]: unknown;
            }[];
            /** Tg Channels */
            tg_channels?: {
                [key: string]: unknown;
            }[];
        };
        /** LegacyOrganizationDocument */
        "LegacyOrganizationDocument-Input": {
            /**
             * Exporttime
             * @default
             */
            exportTime: string;
            /** Tmdbdirectoryconfig */
            tmdbDirectoryConfig: {
                [key: string]: components["schemas"]["LegacyDirectory-Input"];
            };
            /**
             * Version
             * @constant
             */
            version: "1.0";
        };
        /** LegacyOrganizationDocument */
        "LegacyOrganizationDocument-Output": {
            /**
             * Exporttime
             * @default
             */
            exportTime: string;
            /** Tmdbdirectoryconfig */
            tmdbDirectoryConfig: {
                [key: string]: components["schemas"]["LegacyDirectory-Output"];
            };
            /**
             * Version
             * @constant
             */
            version: "1.0";
        };
        /** LegacyQualityScoring */
        LegacyQualityScoring: {
            /** Codec Priority */
            codec_priority?: string[];
            /** Hdr Priority */
            hdr_priority?: string[];
            /** Resolution Priority */
            resolution_priority?: string[];
            /** Scoring Factors */
            scoring_factors?: {
                [key: string]: boolean;
            };
        };
        /** LegacyRulesView */
        LegacyRulesView: {
            /** Revision */
            revision: number;
            /** Tmdbdirectoryconfig */
            tmdbDirectoryConfig: {
                [key: string]: components["schemas"]["LegacyDirectory-Output"];
            };
        };
        /** LegacyRulesWrite */
        LegacyRulesWrite: {
            /** Expected Revision */
            expected_revision: number;
            /** Tmdbdirectoryconfig */
            tmdbDirectoryConfig: {
                [key: string]: components["schemas"]["LegacyDirectory-Input"];
            };
        };
        /** LegacyStrmPlan */
        LegacyStrmPlan: {
            /**
             * Direction
             * @enum {string}
             */
            direction: "adopt" | "rollback";
            /** Expected Revision */
            expected_revision: number;
            /** Original Plan Id */
            original_plan_id?: string | null;
            /** Profile Id */
            profile_id: string;
            /** Relative Paths */
            relative_paths: string[];
        };
        /** LifeMonitorAccountView */
        LifeMonitorAccountView: {
            /** Binding Id */
            binding_id: string;
            /** Blocked Jobs */
            blocked_jobs: components["schemas"]["BlockedJob"][];
            cursor: components["schemas"]["CursorView"] | null;
            /** Error Code */
            error_code: string | null;
            /** Last Poll At Ms */
            last_poll_at_ms: number | null;
            /** Pending Count */
            pending_count: number;
        };
        /** LifeMonitorConfig */
        LifeMonitorConfig: {
            /** Binding Ids */
            binding_ids?: string[];
            /**
             * Debounce Seconds
             * @default 60
             */
            debounce_seconds: number;
            /**
             * Enabled
             * @default false
             */
            enabled: boolean;
            /**
             * Poll Seconds
             * @default 20
             */
            poll_seconds: number;
            /** Watch Dirs */
            watch_dirs?: {
                [key: string]: string[];
            };
        };
        /** LivePage[DeliveryView] */
        LivePage_DeliveryView_: {
            /**
             * Event Cursor
             * @description Largest event_id committed before this response was read; pass it as after_event_id to /api/media/events.
             */
            event_cursor: number;
            /** Items */
            items: components["schemas"]["DeliveryView"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** LivePage[JobView] */
        LivePage_JobView_: {
            /**
             * Event Cursor
             * @description Largest event_id committed before this response was read; pass it as after_event_id to /api/media/events.
             */
            event_cursor: number;
            /** Items */
            items: components["schemas"]["JobView"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** LivePage[SubscriptionView] */
        LivePage_SubscriptionView_: {
            /**
             * Event Cursor
             * @description Largest event_id committed before this response was read; pass it as after_event_id to /api/media/events.
             */
            event_cursor: number;
            /** Items */
            items: components["schemas"]["SubscriptionView"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** MaintenanceDefinition */
        MaintenanceDefinition: {
            /** Binding Ids */
            binding_ids?: string[];
            /**
             * Cron
             * @default 0 4 * * *
             */
            cron: string;
            /** Emby Server Ids */
            emby_server_ids?: string[];
            /**
             * Enabled
             * @default false
             */
            enabled: boolean;
            /**
             * Kind
             * @enum {string}
             */
            kind: "library_poster_refresh" | "cloud_recycle_bin_clear";
            /** Name */
            name: string;
            /** Provider */
            provider?: ("pan115" | "cloud189") | null;
            /** Timeout Seconds */
            timeout_seconds?: number | null;
            /**
             * Timezone
             * @default Asia/Shanghai
             */
            timezone: string;
        };
        /** MaintenancePage */
        MaintenancePage: {
            /** Items */
            items: components["schemas"]["MaintenanceView"][];
            /** Total */
            total: number;
        };
        /** MaintenanceUpdate */
        MaintenanceUpdate: {
            /** Expected Revision */
            expected_revision: number;
            /** Patch */
            patch: {
                [key: string]: unknown;
            };
        };
        /** MaintenanceView */
        MaintenanceView: {
            /** Archived */
            archived: boolean;
            /** Binding Ids */
            binding_ids?: string[];
            /**
             * Cron
             * @default 0 4 * * *
             */
            cron: string;
            /** Emby Server Ids */
            emby_server_ids?: string[];
            /**
             * Enabled
             * @default false
             */
            enabled: boolean;
            /**
             * Kind
             * @enum {string}
             */
            kind: "library_poster_refresh" | "cloud_recycle_bin_clear";
            /** Name */
            name: string;
            /** Next Run At Ms */
            next_run_at_ms: number | null;
            /** Provider */
            provider?: ("pan115" | "cloud189") | null;
            /** Revision */
            revision: number;
            /** Task Id */
            task_id: string;
            /** Timeout Seconds */
            timeout_seconds?: number | null;
            /**
             * Timezone
             * @default Asia/Shanghai
             */
            timezone: string;
        };
        /** ManualSourceChange */
        ManualSourceChange: {
            /** Revision */
            revision: number;
            source: components["schemas"]["ManualSourceView"] | null;
        };
        /** ManualSourceView */
        ManualSourceView: {
            /** Checked At */
            checked_at: string | null;
            /** Enabled */
            enabled: boolean | null;
            /** Masked Ref */
            masked_ref: string | null;
            /** Next Check At */
            next_check_at: string | null;
            /** Provider Id */
            provider_id: string | null;
            /** Reason */
            reason: string | null;
            /** Resource Kind */
            resource_kind: ("share" | "magnet") | null;
            /** Revision */
            revision: number | null;
            /** Source Id */
            source_id: string;
            /** Validation State */
            validation_state: string | null;
        };
        /** ManualSourcesView */
        ManualSourcesView: {
            /** Items */
            items: components["schemas"]["ManualSourceView"][];
            /** Next Cursor */
            next_cursor: string | null;
            /** Revision */
            revision: number;
        };
        /** MappingDocument */
        "MappingDocument-Input": {
            /** Exporttime */
            exportTime?: string | null;
            /** Mappings */
            mappings: components["schemas"]["SeasonMapping"][];
            /**
             * Version
             * @default 1.0
             * @constant
             */
            version: "1.0";
        };
        /** MappingDocument */
        "MappingDocument-Output": {
            /** Exporttime */
            exportTime?: string | null;
            /** Mappings */
            mappings: components["schemas"]["SeasonMapping"][];
            /**
             * Version
             * @default 1.0
             * @constant
             */
            version: "1.0";
        };
        /** MappingImport */
        MappingImport: {
            document: components["schemas"]["MappingDocument-Input"];
            /** Expected Revision */
            expected_revision: number;
            /**
             * Mode
             * @default merge
             * @enum {string}
             */
            mode: "merge" | "replace";
        };
        /** MatchConfig */
        MatchConfig: {
            /**
             * Confidence
             * @default 0.9
             */
            confidence: number;
            /**
             * Margin
             * @default 0.1
             */
            margin: number;
        };
        /** MediaConfig */
        MediaConfig: {
            /**
             * Account Write Concurrency
             * @default 1
             */
            account_write_concurrency: number;
            auto_save_defaults?: components["schemas"]["AutoSaveDefaults"];
            bot_organization?: components["schemas"]["BotOrganizationConfig"];
            /**
             * Cron
             * @default 0 *\/6 * * *
             */
            cron: string;
            /**
             * Heartbeat Seconds
             * @default 20
             */
            heartbeat_seconds: number;
            jobs?: components["schemas"]["JobsConfig"];
            /**
             * Lease Seconds
             * @default 120
             */
            lease_seconds: number;
            match?: components["schemas"]["MatchConfig"];
            /**
             * Network Timeout Seconds
             * @default 30
             */
            network_timeout_seconds: number;
            offline?: components["schemas"]["OfflineConfig"];
            organization?: components["schemas"]["OrganizationConfig-Output"];
            pan115?: components["schemas"]["Pan115Config"];
            playback?: components["schemas"]["PlaybackConfig"];
            postprocess?: components["schemas"]["PostprocessConfig"];
            retention?: components["schemas"]["RetentionConfig"];
            /** Retry Delays Seconds */
            retry_delays_seconds?: number[];
            /**
             * Retry Max Attempts
             * @default 3
             */
            retry_max_attempts: number;
            /**
             * Scan Concurrency
             * @default 2
             */
            scan_concurrency: number;
            /**
             * Scheduler Tick Seconds
             * @default 5
             */
            scheduler_tick_seconds: number;
            search?: components["schemas"]["SearchConfig"];
            /** Season Mappings */
            season_mappings?: components["schemas"]["SeasonMapping"][];
            strm?: components["schemas"]["StrmConfig"];
            subscription_defaults?: components["schemas"]["SubscriptionDefaults"];
            /**
             * Timezone
             * @default Asia/Shanghai
             */
            timezone: string;
            /**
             * Worker Concurrency
             * @default 2
             */
            worker_concurrency: number;
        };
        /** MediaTaskActionReceipt */
        MediaTaskActionReceipt: {
            /** Attempt No */
            attempt_no: number;
            /** Created */
            created: boolean;
            /**
             * Engine
             * @constant
             */
            engine: "media";
            /** Job Id */
            job_id: string;
            /** Revision */
            revision: number;
            /** State */
            state: string;
        };
        /** MediaTaskActions */
        MediaTaskActions: {
            /** Cancel */
            cancel: boolean;
            /** Reprioritize */
            reprioritize: boolean;
            /** Resume */
            resume: boolean;
            /** Retry */
            retry: boolean;
        };
        /** MonitorPatch */
        MonitorPatch: {
            /** Binding Ids */
            binding_ids?: string[] | null;
            /** Debounce Seconds */
            debounce_seconds?: number | null;
            /** Enabled */
            enabled?: boolean | null;
            /** Expected Revision */
            expected_revision: number;
            /** Poll Seconds */
            poll_seconds?: number | null;
            /** Watch Dirs */
            watch_dirs?: {
                [key: string]: string[];
            } | null;
        };
        /** MonitorView */
        MonitorView: {
            /** Accounts */
            accounts: components["schemas"]["LifeMonitorAccountView"][];
            config: components["schemas"]["LifeMonitorConfig"];
            /** Revision */
            revision: number;
        };
        /** NameRecord */
        NameRecord: {
            /** Episode */
            episode?: number | null;
            /** Error */
            error?: string | null;
            /** Media Type */
            media_type?: string | null;
            /** Original */
            original: string;
            /** Renamed */
            renamed?: string | null;
            /** Season */
            season?: number | null;
            /** Status */
            status: string;
            /** Title */
            title?: string | null;
        };
        /** NamingTemplate */
        NamingTemplate: {
            /**
             * Active
             * @default false
             */
            active: boolean;
            /**
             * Description
             * @default
             */
            description: string;
            /**
             * Enabled
             * @default true
             */
            enabled: boolean;
            /** File Template */
            file_template: string;
            /**
             * Media Type
             * @enum {string}
             */
            media_type: "movie" | "tv";
            /** Name */
            name: string;
            /** Template Id */
            template_id: string;
        };
        /** NamingTemplateDefinition */
        NamingTemplateDefinition: {
            /**
             * Description
             * @default
             */
            description: string;
            /**
             * Enabled
             * @default true
             */
            enabled: boolean;
            /** File Template */
            file_template: string;
            /**
             * Media Type
             * @enum {string}
             */
            media_type: "movie" | "tv";
            /** Name */
            name: string;
            /** Template Id */
            template_id: string;
        };
        /** NativeOrganizationDocument */
        "NativeOrganizationDocument-Input": {
            /**
             * Format
             * @constant
             */
            format: "subnotifyhub_organization";
            organization: components["schemas"]["OrganizationConfig-Input"];
            /**
             * Version
             * @constant
             */
            version: 1;
        };
        /** NativeOrganizationDocument */
        "NativeOrganizationDocument-Output": {
            /**
             * Format
             * @constant
             */
            format: "subnotifyhub_organization";
            organization: components["schemas"]["OrganizationConfig-Output"];
            /**
             * Version
             * @constant
             */
            version: 1;
        };
        /** NotificationFeatureView */
        NotificationFeatureView: {
            /** Actions */
            actions?: string[];
            /** Available */
            available: boolean;
            /** Reason */
            reason?: string | null;
            /** Supports Images */
            supports_images: boolean;
            /**
             * Tracked Channels
             * @description Channels whose delivery receipts are tracked
             */
            tracked_channels: string[];
            /**
             * Unsupported Channels
             * @description Configured channels without delivery receipts; they are reported, never sent
             */
            unsupported_channels: string[];
        };
        /** NotificationStatus */
        NotificationStatus: {
            telegram: components["schemas"]["TelegramNotificationStatus"];
        };
        /** NotificationTest */
        NotificationTest: {
            /**
             * Channel
             * @default all
             * @enum {string}
             */
            channel: "all" | "telegram";
        };
        /** NotificationTestResult */
        NotificationTestResult: {
            /** Event Id */
            event_id: string;
            /** Revision */
            revision: number;
            /**
             * State
             * @constant
             */
            state: "pending";
        };
        /** OfflineConfig */
        OfflineConfig: {
            /**
             * Max Poll Seconds
             * @default 300
             */
            max_poll_seconds: number;
            /**
             * Poll Seconds
             * @default 30
             */
            poll_seconds: number;
            /**
             * Review After Seconds
             * @default 86400
             */
            review_after_seconds: number;
        };
        /** OrganizationConditions */
        OrganizationConditions: {
            /** Genre Ids */
            genre_ids?: number[];
            /** Languages */
            languages?: string[];
            /** Origin Countries */
            origin_countries?: string[];
            /** Production Countries */
            production_countries?: string[];
            /** Release Years */
            release_years?: components["schemas"]["OrganizationYears"][];
            /** Title Keywords */
            title_keywords?: string[];
            /** Tmdb Keywords */
            tmdb_keywords?: (number | string)[];
        };
        /** OrganizationConfig */
        "OrganizationConfig-Input": {
            /**
             * Default Operation Mode
             * @default none
             * @enum {string}
             */
            default_operation_mode: "none" | "move" | "copy";
            /**
             * Delete Source Directory
             * @default false
             */
            delete_source_directory: boolean;
            mediahelp_source?: components["schemas"]["DirectoryRuleSource-Input"] | null;
            /** Rules */
            rules?: components["schemas"]["OrganizationRule-Input"][];
            /**
             * Season Directory Format
             * @default season_padded
             * @enum {string}
             */
            season_directory_format: "season_padded" | "season_simple" | "chinese_season" | "short_padded" | "chinese_simple";
            /**
             * Source Cleanup Mode
             * @default empty_only
             * @enum {string}
             */
            source_cleanup_mode: "empty_only" | "reviewed_nonvideo";
            /** Templates */
            templates?: components["schemas"]["NamingTemplate"][];
            /**
             * Year Strategy
             * @default first_air_date
             * @enum {string}
             */
            year_strategy: "first_air_date" | "season_year";
        };
        /** OrganizationConfig */
        "OrganizationConfig-Output": {
            /**
             * Default Operation Mode
             * @default none
             * @enum {string}
             */
            default_operation_mode: "none" | "move" | "copy";
            /**
             * Delete Source Directory
             * @default false
             */
            delete_source_directory: boolean;
            mediahelp_source?: components["schemas"]["DirectoryRuleSource-Output"] | null;
            /** Rules */
            rules?: components["schemas"]["OrganizationRule-Output"][];
            /**
             * Season Directory Format
             * @default season_padded
             * @enum {string}
             */
            season_directory_format: "season_padded" | "season_simple" | "chinese_season" | "short_padded" | "chinese_simple";
            /**
             * Source Cleanup Mode
             * @default empty_only
             * @enum {string}
             */
            source_cleanup_mode: "empty_only" | "reviewed_nonvideo";
            /** Templates */
            templates?: components["schemas"]["NamingTemplate"][];
            /**
             * Year Strategy
             * @default first_air_date
             * @enum {string}
             */
            year_strategy: "first_air_date" | "season_year";
        };
        /** OrganizationConfigView */
        OrganizationConfigView: {
            organization: components["schemas"]["OrganizationConfig-Output"];
            /** Revision */
            revision: number;
        };
        /** OrganizationNaming */
        OrganizationNaming: {
            /** Config Revision */
            config_revision?: number | null;
            /** Rule Ids */
            rule_ids?: string[] | null;
        };
        /** OrganizationPreview */
        OrganizationPreview: {
            /** Analysis Id */
            analysis_id: string;
            /** Analysis Revision */
            analysis_revision: number;
            /** Move */
            move?: boolean | null;
            naming?: components["schemas"]["OrganizationNaming"];
            /** Operation Mode */
            operation_mode?: ("none" | "move" | "copy") | null;
            /**
             * Rename
             * @default false
             */
            rename: boolean;
            /** Selected Match Ids */
            selected_match_ids?: string[] | null;
            selection?: components["schemas"]["OrganizationSelection"] | null;
            /** Target Root Id */
            target_root_id: string;
            /** Task Timeout Seconds */
            task_timeout_seconds?: number | null;
        };
        /** OrganizationRule */
        "OrganizationRule-Input": {
            /** Additional Includes */
            additional_includes?: components["schemas"]["OrganizationConditions"][];
            /**
             * Category Template
             * @default
             */
            category_template: string;
            /** Countries */
            countries?: string[];
            exclude?: components["schemas"]["OrganizationConditions"];
            /** File Template */
            file_template?: string | null;
            /** File Template Id */
            file_template_id?: string | null;
            /** Genre Ids */
            genre_ids?: number[];
            include?: components["schemas"]["OrganizationConditions"];
            /** Keywords */
            keywords?: string[];
            /** Languages */
            languages?: string[];
            /** Max File Bytes */
            max_file_bytes?: number | null;
            /** Max Year */
            max_year?: number | null;
            /** Media Type */
            media_type?: ("movie" | "tv") | null;
            /** Min File Bytes */
            min_file_bytes?: number | null;
            /** Min Year */
            min_year?: number | null;
            /**
             * Priority
             * @default 0
             */
            priority: number;
            /** Rule Id */
            rule_id: string;
            /** Season Template */
            season_template?: string | null;
            /**
             * Title Format
             * @default native
             * @enum {string}
             */
            title_format: "native" | "mediahelp";
            /** Title Template */
            title_template: string;
        };
        /** OrganizationRule */
        "OrganizationRule-Output": {
            /** Additional Includes */
            additional_includes?: components["schemas"]["OrganizationConditions"][];
            /**
             * Category Template
             * @default
             */
            category_template: string;
            /** Countries */
            countries?: string[];
            exclude?: components["schemas"]["OrganizationConditions"];
            /** File Template */
            file_template?: string | null;
            /** File Template Id */
            file_template_id?: string | null;
            /** Genre Ids */
            genre_ids?: number[];
            include?: components["schemas"]["OrganizationConditions"];
            /** Keywords */
            keywords?: string[];
            /** Languages */
            languages?: string[];
            /** Max File Bytes */
            max_file_bytes?: number | null;
            /** Max Year */
            max_year?: number | null;
            /** Media Type */
            media_type?: ("movie" | "tv") | null;
            /** Min File Bytes */
            min_file_bytes?: number | null;
            /** Min Year */
            min_year?: number | null;
            /**
             * Priority
             * @default 0
             */
            priority: number;
            /** Rule Id */
            rule_id: string;
            /** Season Template */
            season_template?: string | null;
            /**
             * Title Format
             * @default native
             * @enum {string}
             */
            title_format: "native" | "mediahelp";
            /** Title Template */
            title_template: string;
        };
        /** OrganizationSelection */
        OrganizationSelection: {
            /** Filter */
            filter?: {
                [key: string]: unknown;
            } | null;
            /** Group Keys */
            group_keys?: string[] | null;
            /** Match Ids */
            match_ids?: string[] | null;
            /** Organization Revision */
            organization_revision?: number | null;
        };
        /** OrganizationTemplateList */
        OrganizationTemplateList: {
            /** Items */
            items: components["schemas"]["NamingTemplate"][];
            /** Revision */
            revision: number;
        };
        /** OrganizationYears */
        OrganizationYears: {
            /** Max Year */
            max_year: number;
            /** Min Year */
            min_year: number;
        };
        /** OrganizeDefinition */
        OrganizeDefinition: {
            /**
             * Cron
             * @default 0 *\/6 * * *
             */
            cron: string;
            /**
             * Enabled
             * @default false
             */
            enabled: boolean;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "organize";
            /** Name */
            name: string;
            /**
             * Notify
             * @default false
             */
            notify: boolean;
            /**
             * Operation Mode
             * @default copy
             * @enum {string}
             */
            operation_mode: "copy" | "move";
            /**
             * Rename
             * @default false
             */
            rename: boolean;
            /** Sources */
            sources: components["schemas"]["OrganizeSource"][];
            target: components["schemas"]["AutomationTarget"];
            /**
             * Timeout Seconds
             * @default 3600
             */
            timeout_seconds: number;
            /**
             * Timezone
             * @default Asia/Shanghai
             */
            timezone: string;
        };
        /** OrganizeSource */
        OrganizeSource: {
            /**
             * Enabled
             * @default true
             */
            enabled: boolean;
            /** Root Id */
            root_id: string;
        };
        /** Page[ArtifactView] */
        Page_ArtifactView_: {
            /** Items */
            items: components["schemas"]["ArtifactView"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** Page[CatalogTitle] */
        Page_CatalogTitle_: {
            /** Items */
            items: components["schemas"]["CatalogTitle"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** Page[ConvertTaskResponse] */
        Page_ConvertTaskResponse_: {
            /** Items */
            items: components["schemas"]["ConvertTaskResponse"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** Page[EventView] */
        Page_EventView_: {
            /** Items */
            items: components["schemas"]["EventView"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** Page[JobView] */
        Page_JobView_: {
            /** Items */
            items: components["schemas"]["JobView"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** Page[PlanActionView] */
        Page_PlanActionView_: {
            /** Items */
            items: components["schemas"]["PlanActionView"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** Page[ProfileView] */
        Page_ProfileView_: {
            /** Items */
            items: components["schemas"]["ProfileView"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** Page[StrmTaskView] */
        Page_StrmTaskView_: {
            /** Items */
            items: components["schemas"]["StrmTaskView"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** Page[SubscriptionItemView] */
        Page_SubscriptionItemView_: {
            /** Items */
            items: components["schemas"]["SubscriptionItemView"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** Page[_Entry] */
        Page__Entry_: {
            /** Items */
            items: components["schemas"]["_Entry"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** Page[_SnapshotEntry] */
        Page__SnapshotEntry_: {
            /** Items */
            items: components["schemas"]["_SnapshotEntry"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Total */
            total?: number | null;
        };
        /** Pan115Config */
        Pan115Config: {
            /**
             * Delay Multiplier
             * @default 1
             */
            delay_multiplier: number;
            /**
             * Delete Seconds
             * @default 0
             */
            delete_seconds: number;
            /**
             * File Operation Seconds
             * @default 0
             */
            file_operation_seconds: number;
            /**
             * Folder Create Seconds
             * @default 0
             */
            folder_create_seconds: number;
            /**
             * Path Lookup Seconds
             * @default 0
             */
            path_lookup_seconds: number;
            /**
             * Rename Seconds
             * @default 0
             */
            rename_seconds: number;
            /**
             * Share Save Seconds
             * @default 0
             */
            share_save_seconds: number;
            /**
             * Task Status Check Seconds
             * @default 0
             */
            task_status_check_seconds: number;
            /**
             * Transfer Wait Max
             * @default 120
             */
            transfer_wait_max: number;
            /**
             * Transfer Wait Multiplier
             * @default 1
             */
            transfer_wait_multiplier: number;
        };
        /** PansouConfig */
        PansouConfig: {
            /**
             * Base Url
             * @default
             */
            base_url: string;
            /** Channels */
            channels?: string[];
            /** Plugins */
            plugins?: string[];
            /**
             * Refresh
             * @default false
             */
            refresh: boolean;
            /**
             * Src
             * @default all
             * @enum {string}
             */
            src: "all" | "tg" | "plugin";
        };
        /** ParamMapping */
        ParamMapping: {
            /** Default Value */
            default_value?: string | null;
            /**
             * Force Override
             * @default false
             */
            force_override: boolean;
            /** New Name */
            new_name: string;
            /** Old Name */
            old_name: string;
        };
        /** PasswordUpdate */
        PasswordUpdate: {
            /** Expected Revision */
            expected_revision: number;
            /** Password */
            password: string | null;
        };
        /** PasswordView */
        PasswordView: {
            /** Binding Id */
            binding_id: string;
            /** Configured */
            configured: boolean;
            /** Revision */
            revision: number;
        };
        /** Patch */
        Patch: {
            /** Display Name */
            display_name?: string | null;
            /** Expected Revision */
            expected_revision: number;
            /** Policy */
            policy?: {
                [key: string]: unknown;
            } | null;
            /** Schedule */
            schedule?: {
                [key: string]: unknown;
            } | null;
            /** Selection */
            selection?: {
                [key: string]: unknown;
            } | null;
            /** Strm Profile Id */
            strm_profile_id?: string | null;
            /** Target */
            target?: {
                [key: string]: unknown;
            } | null;
            /** Title */
            title?: string | null;
            /** Variant */
            variant?: string | null;
        };
        /** PlanActionError */
        PlanActionError: {
            /** Code */
            code: string;
        };
        /** PlanActionView */
        PlanActionView: {
            /** Action Id */
            action_id: string;
            /** After */
            after: {
                [key: string]: unknown;
            };
            /** Before */
            before: {
                [key: string]: unknown;
            };
            /** Depends On */
            depends_on: string[];
            error?: components["schemas"]["PlanActionError"] | null;
            /** File Ref */
            file_ref: {
                [key: string]: unknown;
            };
            /** Kind */
            kind: string;
            /** Ordinal */
            ordinal: number;
            /**
             * State
             * @enum {string}
             */
            state: "pending" | "dispatched" | "confirmed" | "failed" | "unknown" | "skipped";
        };
        /** PlanSummary */
        PlanSummary: {
            /** Counts By Kind */
            counts_by_kind: {
                [key: string]: number;
            };
            /** Total Actions */
            total_actions: number;
        };
        /** PlanView */
        PlanView: {
            /** Conflicts */
            conflicts: {
                [key: string]: unknown;
            }[];
            /** Digest */
            digest: string;
            /** Execution Job Id */
            execution_job_id?: string | null;
            /** Expires At */
            expires_at: string;
            /** Job Id */
            job_id: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "organize" | "strm" | "strm_cleanup" | "strm_adopt" | "share_receive";
            /** Plan Id */
            plan_id: string;
            /** Revision */
            revision: number;
            source_cleanup?: components["schemas"]["SourceCleanupView"] | null;
            /**
             * State
             * @enum {string}
             */
            state: "building" | "ready" | "executing" | "complete" | "partial" | "stale" | "cancelled";
            summary: components["schemas"]["PlanSummary"];
        };
        /** PlaybackConfig */
        PlaybackConfig: {
            /**
             * Cleanup Cron
             * @default 0 3 * * *
             */
            cleanup_cron: string;
            /**
             * Cleanup Enabled
             * @default false
             */
            cleanup_enabled: boolean;
            /**
             * Concurrent Copy Enabled
             * @default false
             */
            concurrent_copy_enabled: boolean;
            /**
             * Copy Retention Days
             * @default 7
             */
            copy_retention_days: number;
            /** Copy Roots */
            copy_roots?: {
                [key: string]: string;
            };
            /**
             * Max Streams
             * @default 4
             */
            max_streams: number;
            /**
             * Max Total Bytes Per Second
             * @default 0
             */
            max_total_bytes_per_second: number;
            /** Share Output Root */
            share_output_root?: string | null;
            /**
             * Share Target Path
             * @default /分享播放
             */
            share_target_path: string;
        };
        /** PostprocessConfig */
        PostprocessConfig: {
            /**
             * Emby Refresh
             * @default false
             */
            emby_refresh: boolean;
            /**
             * Notify
             * @default false
             */
            notify: boolean;
        };
        /** Preview */
        "Preview-Input": {
            analysis_ref?: components["schemas"]["StrmAnalysisRef"] | null;
            /** Snapshot Id */
            snapshot_id: string;
        };
        /** Preview */
        "Preview-Output": {
            /** Actions */
            actions: {
                [key: string]: unknown;
            }[];
            /** Digest */
            digest: string;
            /** Expires At Ms */
            expires_at_ms: number;
            /** Preview Id */
            preview_id: string;
            /** Reason */
            reason: string;
            /** Revision */
            revision: number;
            /** Subscription Id */
            subscription_id: string;
        };
        /** PreviewBody */
        PreviewBody: {
            canonical: components["schemas"]["CanonicalMetadata"];
            /** Episodes */
            episodes?: components["schemas"]["Episode"][];
            /** Filename */
            filename: string;
            /**
             * Media Type
             * @enum {string}
             */
            media_type: "movie" | "tv";
            organization?: components["schemas"]["OrganizationConfig-Input"] | null;
            quality?: components["schemas"]["TechnicalMetadata"];
            /**
             * Rename
             * @default true
             */
            rename: boolean;
            /** Rule Ids */
            rule_ids?: string[] | null;
            /** Size */
            size?: number | null;
            /** Tmdb Id */
            tmdb_id: number;
        };
        /** PreviewView */
        PreviewView: {
            /**
             * Cloud Absolute
             * @default false
             */
            cloud_absolute: boolean;
            /** Relative Path */
            relative_path: string;
            /** Revision */
            revision: number | null;
            /** Rule Id */
            rule_id: string | null;
        };
        /** Priority */
        Priority: {
            /** Expected Revision */
            expected_revision: number;
            /** Priority */
            priority: number;
        };
        /** ProbeResult */
        ProbeResult: {
            /** Auth Enabled */
            auth_enabled?: boolean | null;
            /** Channels Count */
            channels_count?: number | null;
            /** Code */
            code?: string | null;
            /** Plugin Count */
            plugin_count?: number | null;
            /** Plugins Enabled */
            plugins_enabled?: boolean | null;
            /** Protocol */
            protocol?: ("http" | "socks5") | null;
            /** Response Size */
            response_size?: number | null;
            /** Status */
            status?: string | null;
            /** Success */
            success: boolean;
        };
        /** ProfilePatch */
        ProfilePatch: {
            analysis_ref?: components["schemas"]["StrmAnalysisRef"] | null;
            /** Base Url */
            base_url?: string | null;
            /** Binding Id */
            binding_id?: string | null;
            /** Cloud Root Id */
            cloud_root_id?: string | null;
            /** Enabled */
            enabled?: boolean | null;
            /** Expected Revision */
            expected_revision: number;
            /** Extensions */
            extensions?: string[] | null;
            /** Filename Template */
            filename_template?: string | null;
            /** Min File Size Bytes */
            min_file_size_bytes?: number | null;
            /** Mode */
            mode?: ("raw" | "organized") | null;
            /** Name */
            name?: string | null;
            /** Output Root */
            output_root?: string | null;
            /** Play Mode */
            play_mode?: ("auto" | "redirect" | "proxy") | null;
            postprocess?: components["schemas"]["_PostprocessPatch"] | null;
            schedule?: components["schemas"]["_SchedulePatch"] | null;
            /** Simple Naming */
            simple_naming?: boolean | null;
            /** Task Timeout Seconds */
            task_timeout_seconds?: number | null;
        };
        /** ProfileView */
        ProfileView: {
            analysis_ref?: components["schemas"]["StrmAnalysisRef"] | null;
            /** Archived At */
            archived_at: string | null;
            /** Base Url */
            base_url: string;
            /** Binding Id */
            binding_id: string;
            /** Cloud Root Id */
            cloud_root_id: string;
            /** Created At */
            created_at: string;
            /**
             * Enabled
             * @default true
             */
            enabled: boolean;
            /** Extensions */
            extensions?: string[];
            /**
             * Filename Template
             * @default {title}.S{season:02d}E{episode:02d}
             */
            filename_template: string;
            /** Last Job Id */
            last_job_id: string | null;
            /** Last Outcome */
            last_outcome: string | null;
            /** Last Run At */
            last_run_at: string | null;
            /** Mapping Set Id */
            mapping_set_id?: string | null;
            /**
             * Min File Size Bytes
             * @default 0
             */
            min_file_size_bytes: number;
            /**
             * Mode
             * @default raw
             * @enum {string}
             */
            mode: "raw" | "organized";
            /** Name */
            name: string;
            /** Next Run At */
            next_run_at: string | null;
            /** Output Root */
            output_root: string;
            /**
             * Play Mode
             * @default auto
             * @enum {string}
             */
            play_mode: "auto" | "redirect" | "proxy";
            postprocess?: components["schemas"]["PostprocessConfig"];
            /** Profile Id */
            profile_id: string;
            /** Raw Account Label */
            raw_account_label?: string | null;
            /** Revision */
            revision: number;
            schedule?: components["schemas"]["StrmSchedule"];
            /**
             * Simple Naming
             * @default true
             */
            simple_naming: boolean;
            /** Task Timeout Seconds */
            task_timeout_seconds?: number | null;
            /** Updated At */
            updated_at: string;
        };
        /** QueueHistoryEntry */
        QueueHistoryEntry: {
            /** Active Duration Ms */
            active_duration_ms: number;
            /** Error Code */
            error_code: string | null;
            /** Finished At */
            finished_at: string;
            /** Job Id */
            job_id: string;
            /** Kind */
            kind: string;
            /** Started At */
            started_at: string | null;
            /**
             * State
             * @enum {string}
             */
            state: "succeeded" | "partial_success" | "failed" | "cancelled";
            /** Subject Ref */
            subject_ref: string;
            /** Wall Duration Ms */
            wall_duration_ms: number;
        };
        /** QueuePatch */
        QueuePatch: {
            /** Expected Revision */
            expected_revision: number;
            /** Paused */
            paused?: boolean | null;
            /** Scheduler Paused */
            scheduler_paused?: boolean | null;
        };
        /** QueueView */
        QueueView: {
            /** Queue Paused */
            queue_paused: boolean;
            /** Revision */
            revision: number;
            /** Scheduler Paused */
            scheduler_paused: boolean;
        };
        /** RapidRetryReceipt */
        RapidRetryReceipt: {
            /**
             * Engine
             * @constant
             */
            engine: "rapid";
            /** Error Code */
            error_code: string | null;
            /**
             * Status
             * @constant
             */
            status: "pending";
            /** Task Id */
            task_id: string;
        };
        /** Re0Config */
        Re0Config: {
            /**
             * Access Mode
             * @default auto
             * @enum {string}
             */
            access_mode: "auto" | "web" | "telegram_bot" | "api";
            /**
             * Base Url
             * @default https://re0.me
             */
            base_url: string;
            /** Bot Username */
            bot_username?: string | null;
            /** Client Id */
            client_id?: string | null;
            /** Credential Ref */
            credential_ref?: string | null;
            /**
             * Protocol
             * @default hdhive_openapi_oauth
             * @constant
             */
            protocol: "hdhive_openapi_oauth";
            /** Redirect Uri */
            redirect_uri?: string | null;
            unlock?: components["schemas"]["UnlockBudget"];
        };
        /** ReceiptView */
        ReceiptView: {
            /** Attempt No */
            attempt_no: number;
            /** Created */
            created: boolean;
            /** Job Id */
            job_id: string;
            /** Revision */
            revision: number;
            /** State */
            state: string;
        };
        /** ReceivePage */
        ReceivePage: {
            /** Items */
            items: components["schemas"]["ReceivedCopy"][];
            /** Next Cursor */
            next_cursor: string | null;
        };
        /** ReceivePreview */
        ReceivePreview: {
            /** Binding Id */
            binding_id: string;
            /** Expected Revision */
            expected_revision: number;
            selection: components["schemas"]["ReceiveSelection"];
            /** Target Root Id */
            target_root_id: string;
        };
        /** ReceiveSelection */
        ReceiveSelection: {
            /** Entry Keys */
            entry_keys?: string[] | null;
            filter?: components["schemas"]["ShareFilters"] | null;
            /** Group Keys */
            group_keys?: string[] | null;
            /** Organization Revision */
            organization_revision?: number | null;
        };
        /** ReceivedCopy */
        ReceivedCopy: {
            /** Binding Id */
            binding_id: string;
            /** Copy Id */
            copy_id: string;
            /** File Id */
            file_id: string;
            /** Name */
            name: string;
            /** Size */
            size: number;
            /** Source Id */
            source_id: string;
            /** State */
            state: string;
            /** Touched At Ms */
            touched_at_ms: number;
        };
        /** ReferenceView */
        ReferenceView: {
            /** Condition Fields */
            condition_fields: string[];
            /** Integer Template Fields */
            integer_template_fields: string[];
            /** Legacy Condition Fields */
            legacy_condition_fields: string[];
            /** Rule Templates */
            rule_templates: {
                [key: string]: string[];
            };
            /** Season Directory Formats */
            season_directory_formats: {
                [key: string]: string;
            };
            /** Template Fields */
            template_fields: string[];
            /** Title Styles */
            title_styles: {
                [key: string]: string;
            };
        };
        /** Refetch */
        Refetch: {
            /** Episode */
            episode?: number | null;
            /** Expected Revision */
            expected_revision: number;
            /** Season */
            season?: number | null;
            seasons_episodes?: components["schemas"]["RefetchScope"] | null;
        };
        /** RefetchScope */
        RefetchScope: {
            /** Episodes */
            episodes: {
                [key: string]: "all" | number[];
            };
            /** Seasons */
            seasons: number[];
        };
        /** RenameMetadata */
        RenameMetadata: {
            /** Audio */
            audio?: string | null;
            /** Audio Codec */
            audio_codec?: string | null;
            /** Codec */
            codec?: string | null;
            /** Day */
            day?: number | null;
            /** Episode */
            episode?: number | null;
            /** Episode Title */
            episode_title?: string | null;
            /** Format */
            format?: string | null;
            /** Group */
            group?: string | null;
            /** Hdr */
            hdr?: string | null;
            /** Language */
            language?: string | null;
            /** Media Type */
            media_type?: ("movie" | "tv" | "variety" | "anime" | "documentary" | "unknown") | null;
            /** Month */
            month?: number | null;
            /** Quality */
            quality?: string | null;
            /** Season */
            season?: number | null;
            /** Source */
            source?: string | null;
            /** Subtitle */
            subtitle?: string | null;
            /** Title */
            title?: string | null;
            /** Year */
            year?: number | null;
        };
        /** RenameTemplateList */
        RenameTemplateList: {
            /** Items */
            items: components["schemas"]["Template"][];
            /** Variables */
            variables: string[];
        };
        /** Resume */
        Resume: {
            analysis_ref?: components["schemas"]["AnalysisRef"] | null;
            /** Expected Revision */
            expected_revision: number;
            /** Reason */
            reason: string;
        };
        /** RetentionConfig */
        RetentionConfig: {
            /**
             * Event Days
             * @default 7
             */
            event_days: number;
            /**
             * Job Days
             * @default 90
             */
            job_days: number;
            /**
             * Snapshot Days
             * @default 30
             */
            snapshot_days: number;
        };
        /** Review */
        Review: {
            /** Expected Revision */
            expected_revision: number;
            /** Operation Key */
            operation_key: string;
            /**
             * Resolution
             * @enum {string}
             */
            resolution: "completed" | "not_applied";
        };
        /** Revision */
        Revision: {
            /** Expected Revision */
            expected_revision: number;
        };
        /** RulePage */
        RulePage: {
            /** Items */
            items: components["schemas"]["OrganizationRule-Output"][];
            /** Revision */
            revision: number;
        };
        /** RuleUpsert */
        RuleUpsert: {
            /** Expected Revision */
            expected_revision: number;
            rule: components["schemas"]["OrganizationRule-Input"];
        };
        /** RuleView */
        RuleView: {
            /** Revision */
            revision: number;
            rule: components["schemas"]["OrganizationRule-Output"];
        };
        /** Run */
        Run: {
            analysis_ref?: components["schemas"]["StrmAnalysisRef"] | null;
            /** Expected Revision */
            expected_revision: number;
            /** File Refs */
            file_refs?: components["schemas"]["FileRef"][];
            /**
             * Mode
             * @enum {string}
             */
            mode: "full" | "incremental" | "repair";
            /** Snapshot Id */
            snapshot_id?: string | null;
        };
        /** SampleParameters */
        SampleParameters: {
            /** Params */
            params: {
                [key: string]: string;
            };
            /** Sample File */
            sample_file: string;
            /** Sample Url */
            sample_url: string;
        };
        /** SearchConfig */
        SearchConfig: {
            /**
             * Budget Seconds
             * @default 120
             */
            budget_seconds: number;
            dian115?: components["schemas"]["Dian115Config"];
            /**
             * Max Candidates
             * @default 5000
             */
            max_candidates: number;
            /**
             * Max Hits
             * @default 2000
             */
            max_hits: number;
            /**
             * Max Keywords
             * @default 5
             */
            max_keywords: number;
            /**
             * Max Pages
             * @default 3
             */
            max_pages: number;
            /**
             * Max Result Bytes
             * @default 2097152
             */
            max_result_bytes: number;
            pansou?: components["schemas"]["PansouConfig"];
            re0?: components["schemas"]["Re0Config"];
            /**
             * Request Timeout Seconds
             * @default 30
             */
            request_timeout_seconds: number;
            /** Sources */
            sources?: components["schemas"]["SearchSource"][];
            tg?: components["schemas"]["TelegramConfig"];
            tg_private?: components["schemas"]["TelegramPrivate"];
            validation?: components["schemas"]["ValidationBudget"];
        };
        /** SearchSource */
        SearchSource: {
            /** Enabled */
            enabled: boolean;
            /**
             * Id
             * @enum {string}
             */
            id: "tg_public" | "tg_private" | "pansou" | "re0" | "dian115" | "crawler" | "manual";
        };
        /** SearchSourceWarning */
        SearchSourceWarning: {
            /** Code */
            code: string;
            /** Source */
            source: string;
        };
        /** SeasonMapping */
        SeasonMapping: {
            /**
             * Enabled
             * @default true
             */
            enabled: boolean;
            /** Mappings */
            mappings: components["schemas"]["EpisodeMapping"][];
            /**
             * Notes
             * @default
             */
            notes: string;
            /** Title */
            title: string;
            /** Tmdb Id */
            tmdb_id: number;
        };
        /** ShareAnalysisPayload */
        ShareAnalysisPayload: {
            /** Binding Id */
            binding_id?: string | null;
            /**
             * Mode
             * @default raw
             * @enum {string}
             */
            mode: "raw" | "tmdb";
            /** Password */
            password?: string | null;
            /** Provider */
            provider?: ("pan115" | "quark" | "uc" | "cloud189") | null;
            /** Root Entry Key */
            root_entry_key?: string | null;
            /** Url */
            url: string;
        };
        /** ShareAnalysisView */
        ShareAnalysisView: {
            /** Analysis Id */
            analysis_id: string;
            /** Complete */
            complete: boolean;
            /** Created At Ms */
            created_at_ms: number;
            /** Directories */
            directories?: {
                [key: string]: string;
            }[];
            /** Finished At Ms */
            finished_at_ms: number | null;
            /** Job Id */
            job_id: string;
            /**
             * Mode
             * @enum {string}
             */
            mode: "raw" | "tmdb";
            /** Organization Revision */
            organization_revision: number;
            /** Revision */
            revision: number;
            /** Source */
            source: {
                [key: string]: unknown;
            };
            /** State */
            state: string;
            /** Summary */
            summary: {
                [key: string]: unknown;
            };
            /** Truncated */
            truncated: boolean;
        };
        /** ShareBatchCorrection */
        ShareBatchCorrection: {
            /**
             * Decision
             * @enum {string}
             */
            decision: "manual" | "review" | "ignored";
            /** Episode Map */
            episode_map?: {
                [key: string]: components["schemas"]["_AnalysisEpisode"][];
            };
            /** Episodes */
            episodes?: components["schemas"]["_AnalysisEpisode"][];
            /** Expected Revision */
            expected_revision: number;
            /** Media Type */
            media_type?: ("movie" | "tv") | null;
            selection: components["schemas"]["ReceiveSelection"];
            /** Title */
            title?: string | null;
            /** Tmdb Id */
            tmdb_id?: number | null;
        };
        /** ShareCorrected */
        ShareCorrected: {
            /** Analysis Id */
            analysis_id: string;
            /** Items */
            items: components["schemas"]["ShareFileView"][];
            /** Revision */
            revision: number;
        };
        /** ShareCorrectedFile */
        ShareCorrectedFile: {
            /** Analysis Revision */
            analysis_revision: number;
            /** Candidates */
            candidates: {
                [key: string]: unknown;
            }[];
            /** Canonical */
            canonical: {
                [key: string]: unknown;
            } | null;
            /** Companion Entry Key */
            companion_entry_key: string | null;
            /** Confidence */
            confidence: number;
            /** Decision */
            decision: string;
            /** Entry Key */
            entry_key: string;
            /** Episodes */
            episodes: {
                [key: string]: unknown;
            }[];
            /** Group Key */
            group_key: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "video" | "subtitle" | "other";
            /** Manual Identity */
            manual_identity: {
                [key: string]: unknown;
            } | null;
            /**
             * Media Hint
             * @enum {string}
             */
            media_hint: "movie" | "tv" | "unknown";
            /** Media Type */
            media_type: string | null;
            /** Name */
            name: string;
            /**
             * Organization State
             * @enum {string}
             */
            organization_state: "pending" | "confirmed" | "partial" | "failed" | "unknown";
            /** Organization Target */
            organization_target: {
                [key: string]: unknown;
            } | null;
            /** Original */
            original: {
                [key: string]: unknown;
            };
            /** Quality */
            quality: {
                [key: string]: unknown;
            };
            /** Reasons */
            reasons: string[];
            /** Relative Path */
            relative_path: string;
            /** Sha1 */
            sha1: string | null;
            /** Size */
            size: number | null;
            /** Title */
            title: string;
            /** Tmdb Id */
            tmdb_id: number | null;
            /** Year */
            year: number | null;
        };
        /** ShareFilePage */
        ShareFilePage: {
            /** Items */
            items: components["schemas"]["ShareFileView"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Organization Revision */
            organization_revision: number;
            /** Revision */
            revision: number;
            /** Total */
            total?: number | null;
        };
        /** ShareFileView */
        ShareFileView: {
            /** Candidates */
            candidates: {
                [key: string]: unknown;
            }[];
            /** Canonical */
            canonical: {
                [key: string]: unknown;
            } | null;
            /** Companion Entry Key */
            companion_entry_key: string | null;
            /** Confidence */
            confidence: number;
            /** Decision */
            decision: string;
            /** Entry Key */
            entry_key: string;
            /** Episodes */
            episodes: {
                [key: string]: unknown;
            }[];
            /** Group Key */
            group_key: string;
            /**
             * Kind
             * @enum {string}
             */
            kind: "video" | "subtitle" | "other";
            /** Manual Identity */
            manual_identity: {
                [key: string]: unknown;
            } | null;
            /**
             * Media Hint
             * @enum {string}
             */
            media_hint: "movie" | "tv" | "unknown";
            /** Media Type */
            media_type: string | null;
            /** Name */
            name: string;
            /**
             * Organization State
             * @enum {string}
             */
            organization_state: "pending" | "confirmed" | "partial" | "failed" | "unknown";
            /** Organization Target */
            organization_target: {
                [key: string]: unknown;
            } | null;
            /** Original */
            original: {
                [key: string]: unknown;
            };
            /** Quality */
            quality: {
                [key: string]: unknown;
            };
            /** Reasons */
            reasons: string[];
            /** Relative Path */
            relative_path: string;
            /** Sha1 */
            sha1: string | null;
            /** Size */
            size: number | null;
            /** Title */
            title: string;
            /** Tmdb Id */
            tmdb_id: number | null;
            /** Year */
            year: number | null;
        };
        /** ShareFilters */
        ShareFilters: {
            /** Decision */
            decision?: ("auto" | "manual" | "review" | "ignored" | "raw") | null;
            /** Group Key */
            group_key?: string | null;
            /** Media Hint */
            media_hint?: ("movie" | "tv" | "unknown") | null;
            /** Media Type */
            media_type?: ("movie" | "tv") | null;
            /** Organization State */
            organization_state?: ("pending" | "confirmed" | "partial" | "failed" | "unknown") | null;
            /** Title */
            title?: string | null;
            /** Tmdb Id */
            tmdb_id?: number | null;
            /** Year */
            year?: number | null;
        };
        /** ShareGroupPage */
        ShareGroupPage: {
            /** Items */
            items: components["schemas"]["ShareGroupView"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Organization Revision */
            organization_revision: number;
            /** Revision */
            revision: number;
            /** Total */
            total?: number | null;
        };
        /** ShareGroupView */
        ShareGroupView: {
            /** Episode Count */
            episode_count: number;
            /** File Count */
            file_count: number;
            /** Group Key */
            group_key: string;
            /**
             * Media Hint
             * @enum {string}
             */
            media_hint: "movie" | "tv" | "unknown";
            /** Media Type */
            media_type: string | null;
            /** Quality Bytes */
            quality_bytes: {
                [key: string]: unknown;
            };
            /** Quality Distributions */
            quality_distributions: {
                [key: string]: unknown;
            };
            /** Seasons */
            seasons: number[];
            /** Source Directories */
            source_directories: string[];
            /** Source Directories Truncated */
            source_directories_truncated: boolean;
            /** Title */
            title: string;
            /** Tmdb Id */
            tmdb_id: number | null;
            /** Total Bytes */
            total_bytes: number;
            /** Version Files */
            version_files: number;
            /** Year */
            year: number | null;
        };
        /** ShareSource */
        ShareSource: {
            /** Password */
            password?: string | null;
            /** Url */
            url: string;
        };
        /** SourceAdd */
        SourceAdd: {
            /** Expected Revision */
            expected_revision: number;
            /** Password */
            password?: string | null;
            /** Resource Kind */
            resource_kind?: ("share" | "magnet") | null;
            /** Url */
            url: string;
        };
        /** SourceCleanupView */
        SourceCleanupView: {
            /** Directories */
            directories: {
                [key: string]: unknown;
            }[];
            /** Files */
            files: {
                [key: string]: unknown;
            }[];
            /**
             * Mode
             * @enum {string}
             */
            mode: "empty_only" | "reviewed_nonvideo";
        };
        /** SourceDirectory */
        "SourceDirectory-Input": {
            directory: components["schemas"]["LegacyDirectory-Input"];
            /** Name */
            name: string;
        };
        /** SourceDirectory */
        "SourceDirectory-Output": {
            directory: components["schemas"]["LegacyDirectory-Output"];
            /** Name */
            name: string;
        };
        /** SourcePatch */
        SourcePatch: {
            /** Enabled */
            enabled?: boolean | null;
            /** Expected Revision */
            expected_revision: number;
            /** Password */
            password?: string | null;
            /** Resource Kind */
            resource_kind?: ("share" | "magnet") | null;
            /** Url */
            url?: string | null;
        };
        /** SpaceGuard */
        SpaceGuard: {
            /**
             * Enabled
             * @default false
             */
            enabled: boolean;
            /**
             * Min Free Bytes
             * @default 0
             */
            min_free_bytes: number;
        };
        /** StrmAnalysisRef */
        StrmAnalysisRef: {
            /** Analysis Id */
            analysis_id: string;
            /** Revision */
            revision: number;
        };
        /** StrmConfig */
        StrmConfig: {
            /**
             * Base Url
             * @default
             */
            base_url: string;
            /**
             * Min File Size Bytes
             * @default 0
             */
            min_file_size_bytes: number;
            /**
             * Play Mode
             * @default auto
             * @enum {string}
             */
            play_mode: "auto" | "redirect" | "proxy";
            /**
             * Simple Naming
             * @default true
             */
            simple_naming: boolean;
            /** Url Parameters */
            url_parameters?: {
                [key: string]: string;
            };
        };
        /** StrmModeFeatures */
        StrmModeFeatures: {
            organized: components["schemas"]["FeatureView"];
            raw: components["schemas"]["FeatureView"];
        };
        /** StrmProfileCreate */
        StrmProfileCreate: {
            analysis_ref?: components["schemas"]["StrmAnalysisRef"] | null;
            /**
             * Base Url
             * @default
             */
            base_url: string;
            /** Binding Id */
            binding_id: string;
            /** Cloud Root Id */
            cloud_root_id: string;
            /**
             * Enabled
             * @default true
             */
            enabled: boolean;
            /** Extensions */
            extensions?: string[];
            /**
             * Filename Template
             * @default {title}.S{season:02d}E{episode:02d}
             */
            filename_template: string;
            /** Mapping Set Id */
            mapping_set_id?: string | null;
            /**
             * Min File Size Bytes
             * @default 0
             */
            min_file_size_bytes: number;
            /**
             * Mode
             * @default raw
             * @enum {string}
             */
            mode: "raw" | "organized";
            /** Name */
            name: string;
            /** Output Root */
            output_root: string;
            /**
             * Play Mode
             * @default auto
             * @enum {string}
             */
            play_mode: "auto" | "redirect" | "proxy";
            postprocess?: components["schemas"]["PostprocessConfig"];
            schedule?: components["schemas"]["StrmSchedule"];
            /**
             * Simple Naming
             * @default true
             */
            simple_naming: boolean;
            /** Task Timeout Seconds */
            task_timeout_seconds?: number | null;
        };
        /** StrmSchedule */
        StrmSchedule: {
            /**
             * Cron
             * @default 0 *\/6 * * *
             */
            cron: string;
            /**
             * Enabled
             * @default false
             */
            enabled: boolean;
            /**
             * Timezone
             * @default Asia/Shanghai
             */
            timezone: string;
        };
        /** StrmTaskDefinition */
        StrmTaskDefinition: {
            /**
             * Base Url
             * @default
             */
            base_url: string;
            /** Binding Id */
            binding_id: string;
            /**
             * Enabled
             * @default true
             */
            enabled: boolean;
            /** Name */
            name: string;
            /** Path Mappings */
            path_mappings?: components["schemas"]["TaskMapping"][];
            postprocess?: components["schemas"]["PostprocessConfig"];
            schedule?: components["schemas"]["StrmSchedule"];
            /** Task Timeout Seconds */
            task_timeout_seconds?: number | null;
        };
        /** StrmTaskView */
        StrmTaskView: {
            /** Archived */
            archived: boolean;
            /**
             * Base Url
             * @default
             */
            base_url: string;
            /** Binding Id */
            binding_id: string;
            /**
             * Enabled
             * @default true
             */
            enabled: boolean;
            /** Last Job Id */
            last_job_id: string | null;
            /** Last State */
            last_state: string | null;
            /** Name */
            name: string;
            /** Next Run At Ms */
            next_run_at_ms: number | null;
            /** Path Mappings */
            path_mappings?: components["schemas"]["TaskMapping"][];
            postprocess?: components["schemas"]["PostprocessConfig"];
            /** Revision */
            revision: number;
            schedule?: components["schemas"]["StrmSchedule"];
            /** Task Id */
            task_id: string;
            /** Task Timeout Seconds */
            task_timeout_seconds?: number | null;
        };
        /** StrmUrlParameterView */
        StrmUrlParameterView: {
            /** Defaults */
            defaults: {
                [key: string]: string;
            };
            /** Parameters */
            parameters: {
                [key: string]: string;
            };
            /** Revision */
            revision: number;
        };
        /** StrmUrlParameters */
        StrmUrlParameters: {
            /** Expected Revision */
            expected_revision: number;
            /** Parameters */
            parameters: {
                [key: string]: string;
            };
        };
        /** SubscriptionCleanupConfig */
        SubscriptionCleanupConfig: {
            /** Accounts */
            accounts?: {
                [key: string]: boolean;
            };
            /**
             * Archive Cloud
             * @default false
             */
            archive_cloud: boolean;
            /**
             * Archive Strm
             * @default false
             */
            archive_strm: boolean;
            /** Inactive Days */
            inactive_days?: number | null;
            /**
             * Mode
             * @default global
             * @enum {string}
             */
            mode: "global" | "per_account";
            /** Upgrade Accounts */
            upgrade_accounts?: {
                [key: string]: boolean;
            };
            /**
             * Upgrade Cloud
             * @default false
             */
            upgrade_cloud: boolean;
            /**
             * Upgrade Strm
             * @default false
             */
            upgrade_strm: boolean;
        };
        /** SubscriptionCreate */
        SubscriptionCreate: {
            /** Display Name */
            display_name?: string | null;
            /**
             * Lifecycle
             * @default active
             * @enum {string}
             */
            lifecycle: "active" | "paused";
            /**
             * Media Type
             * @enum {string}
             */
            media_type: "movie" | "tv";
            policy?: components["schemas"]["SubscriptionPolicy-Input"];
            /**
             * Run Immediately
             * @default false
             */
            run_immediately: boolean;
            schedule?: components["schemas"]["SubscriptionSchedule"];
            /** Selection */
            selection?: {
                [key: string]: unknown;
            };
            /** Strm Profile Id */
            strm_profile_id?: string | null;
            target?: components["schemas"]["SubscriptionTargetInput"] | null;
            /** Title */
            title: string;
            /** Tmdb Id */
            tmdb_id: number;
            /**
             * Variant
             * @default default
             */
            variant: string;
        };
        /** SubscriptionDefaults */
        SubscriptionDefaults: {
            cleanup?: components["schemas"]["SubscriptionCleanupConfig"];
            /**
             * Enable Rapid
             * @default false
             */
            enable_rapid: boolean;
            file_filter?: components["schemas"]["FileFilter"];
            quality?: components["schemas"]["SubscriptionQuality"];
            /** Search Keywords */
            search_keywords?: string[];
            /** Search Sources */
            search_sources?: ("tg_public" | "tg_private" | "pansou" | "re0" | "dian115" | "crawler" | "manual")[] | null;
            /** Source Providers */
            source_providers?: string[] | null;
            space_guard?: components["schemas"]["SpaceGuard"];
            target?: components["schemas"]["SubscriptionTarget"] | null;
            validation_budget?: components["schemas"]["ValidationBudgetOverride"] | null;
        };
        /** SubscriptionDefaultsView */
        SubscriptionDefaultsView: {
            cleanup: components["schemas"]["SubscriptionCleanupConfig"];
            organization: components["schemas"]["OrganizationConfig-Output"];
            policy: components["schemas"]["SubscriptionPolicy-Output"];
            /** Revision */
            revision: number;
            schedule: components["schemas"]["SubscriptionSchedule"];
            target: components["schemas"]["SubscriptionTarget"] | null;
        };
        /** SubscriptionItemView */
        SubscriptionItemView: {
            /**
             * Acquisition State
             * @enum {string}
             */
            acquisition_state: "wanted" | "waiting" | "verified" | "unknown";
            /** Artifact Id */
            artifact_id: string | null;
            /**
             * Artifact State
             * @enum {string}
             */
            artifact_state: "not_requested" | "pending" | "committed" | "failed";
            /** Binding Id */
            binding_id: string | null;
            /** Episode */
            episode: number;
            /** Expected Air At */
            expected_air_at: string | null;
            /** File Id */
            file_id: string | null;
            /** Season */
            season: number;
            /** Subscription Id */
            subscription_id: string;
            /** Verified At */
            verified_at: string | null;
        };
        /** SubscriptionPolicy */
        "SubscriptionPolicy-Input": {
            /**
             * Continue Ongoing
             * @default true
             */
            continue_ongoing: boolean;
            /**
             * Enable Rapid
             * @default false
             */
            enable_rapid: boolean;
            file_filter?: components["schemas"]["FileFilter"] | null;
            /**
             * Generate Strm
             * @default false
             */
            generate_strm: boolean;
            /** Inherit Defaults */
            inherit_defaults?: string[];
            /**
             * Organize
             * @description null follows the TMDB directory rules for this media type at run acceptance
             */
            organize?: boolean | null;
            /**
             * Pause When Complete
             * @default true
             */
            pause_when_complete: boolean;
            postprocess?: components["schemas"]["PostprocessConfig"];
            quality?: components["schemas"]["SubscriptionQuality"] | null;
            /** Search Keywords */
            search_keywords?: string[];
            /** Search Sources */
            search_sources?: string[] | null;
            /** Source Providers */
            source_providers?: string[] | null;
            space_guard?: components["schemas"]["SpaceGuard"] | null;
            /** Task Timeout Seconds */
            task_timeout_seconds?: number | null;
            validation_budget?: components["schemas"]["ValidationBudgetOverride"] | null;
        };
        /** SubscriptionPolicy */
        "SubscriptionPolicy-Output": {
            /**
             * Continue Ongoing
             * @default true
             */
            continue_ongoing: boolean;
            /**
             * Enable Rapid
             * @default false
             */
            enable_rapid: boolean;
            file_filter?: components["schemas"]["FileFilter"] | null;
            /**
             * Generate Strm
             * @default false
             */
            generate_strm: boolean;
            /** Inherit Defaults */
            inherit_defaults?: string[];
            /**
             * Organize
             * @description null follows the TMDB directory rules for this media type at run acceptance
             */
            organize?: boolean | null;
            /**
             * Pause When Complete
             * @default true
             */
            pause_when_complete: boolean;
            postprocess?: components["schemas"]["PostprocessConfig"];
            quality?: components["schemas"]["SubscriptionQuality"] | null;
            /** Search Keywords */
            search_keywords?: string[];
            /** Search Sources */
            search_sources?: string[] | null;
            /** Source Providers */
            source_providers?: string[] | null;
            space_guard?: components["schemas"]["SpaceGuard"] | null;
            /** Task Timeout Seconds */
            task_timeout_seconds?: number | null;
            validation_budget?: components["schemas"]["ValidationBudgetOverride"] | null;
        };
        /** SubscriptionQuality */
        SubscriptionQuality: {
            /** Excluded Keywords */
            excluded_keywords?: string[];
            legacy_scoring?: components["schemas"]["LegacyQualityScoring"] | null;
            /** Min Resolution */
            min_resolution?: string | null;
            /** Preferred Hdr */
            preferred_hdr?: string[];
            /** Preferred Video Codecs */
            preferred_video_codecs?: string[];
        };
        /** SubscriptionRecommendation */
        SubscriptionRecommendation: {
            /** Backdrop Path */
            backdrop_path?: string | null;
            /**
             * Backdrop Url
             * @description backdrop_path, served the same way as poster_url
             */
            backdrop_url?: string | null;
            /** First Air Date */
            first_air_date?: string | null;
            /** Id */
            id: number;
            /**
             * Media Type
             * @enum {string}
             */
            media_type: "movie" | "tv";
            /** Name */
            name?: string | null;
            /** Original Name */
            original_name?: string | null;
            /** Original Title */
            original_title?: string | null;
            /** Overview */
            overview?: string | null;
            /** Poster Path */
            poster_path?: string | null;
            /**
             * Poster Url
             * @description poster_path served as a local /poster_cache/ URL, or the TMDB image URL when the cache is unavailable
             */
            poster_url?: string | null;
            /** Release Date */
            release_date?: string | null;
            /** Title */
            title?: string | null;
            /** Vote Average */
            vote_average?: number | null;
        };
        /** SubscriptionRecommendations */
        SubscriptionRecommendations: {
            /** Items */
            items: components["schemas"]["SubscriptionRecommendation"][];
            /** Next Page */
            next_page: number | null;
        };
        /** SubscriptionSchedule */
        SubscriptionSchedule: {
            /**
             * Cron
             * @default 0 *\/6 * * *
             */
            cron: string;
            /**
             * Enabled
             * @default false
             */
            enabled: boolean;
            /**
             * Timezone
             * @default Asia/Shanghai
             */
            timezone: string;
        };
        /** SubscriptionTarget */
        SubscriptionTarget: {
            /** Binding Id */
            binding_id: string;
            /** Root Id */
            root_id: string;
        };
        /** SubscriptionTargetInput */
        SubscriptionTargetInput: {
            /** Binding Id */
            binding_id: string;
            /** Root Id */
            root_id?: string | null;
        };
        /** SubscriptionView */
        SubscriptionView: {
            /**
             * Backdrop Url
             * @description Backdrop, served the same way as poster_url
             */
            backdrop_url?: string | null;
            /**
             * Completion
             * @enum {string}
             */
            completion: "unknown" | "incomplete" | "complete";
            /** Created At */
            created_at: string;
            /** Created By */
            created_by: string;
            /** Created Origin */
            created_origin: string;
            /** Display Name */
            display_name: string | null;
            /** Effective Sources */
            effective_sources?: string[];
            /** Excluded Sources */
            excluded_sources?: {
                [key: string]: unknown;
            }[];
            /** Last Outcome */
            last_outcome: string | null;
            /** Last Run At */
            last_run_at: string | null;
            /** Last Saved At */
            last_saved_at?: string | null;
            /** Latest Job Id */
            latest_job_id: string | null;
            /** Latest Job State */
            latest_job_state?: string | null;
            /**
             * Lifecycle
             * @enum {string}
             */
            lifecycle: "active" | "paused" | "archived";
            /**
             * Media Type
             * @enum {string}
             */
            media_type: "movie" | "tv";
            /** Next Run At */
            next_run_at: string | null;
            /** Owner Key */
            owner_key: string;
            /** Policy */
            policy: {
                [key: string]: unknown;
            };
            /**
             * Poster Url
             * @description Poster: a local /poster_cache/ URL, or the TMDB image URL when the cache is unavailable; null until a run has read TMDB
             */
            poster_url?: string | null;
            /** Progress */
            progress: {
                [key: string]: number | null;
            };
            /** Revision */
            revision: number;
            /** Schedule */
            schedule: {
                [key: string]: unknown;
            };
            /** Selection */
            selection: {
                [key: string]: unknown;
            };
            /** Strm Profile Id */
            strm_profile_id: string | null;
            /** Subscription Id */
            subscription_id: string;
            /** Target */
            target: {
                [key: string]: unknown;
            };
            /** Title */
            title: string;
            /** Tmdb Id */
            tmdb_id: number;
            /** Updated At */
            updated_at: string;
            /** Variant */
            variant: string;
            /** Warnings */
            warnings?: string[];
            /**
             * Year
             * @description First air or release year reported by TMDB; null until a run has read TMDB
             */
            year?: number | null;
        };
        /** TaskCenterActions */
        TaskCenterActions: {
            /** Cancel */
            cancel: boolean;
            /** Retry */
            retry: boolean;
        };
        /** TaskCenterDedupTask */
        TaskCenterDedupTask: {
            actions: components["schemas"]["TaskCenterActions"];
            /** Completed At */
            completed_at: string | null;
            /** Created At */
            created_at: string | null;
            /**
             * Engine
             * @constant
             */
            engine: "dedup";
            /** Native State */
            native_state: string;
            /** Progress */
            progress: number;
            /** Scanned Count */
            scanned_count: number;
            /** Started At */
            started_at: string | null;
            /** Task Id */
            task_id: string;
            /** Total Count */
            total_count: number;
            /** Version */
            version: string;
        };
        /** TaskCenterMediaJob */
        TaskCenterMediaJob: {
            actions: components["schemas"]["MediaTaskActions"];
            /** Active Duration Ms */
            active_duration_ms: number;
            /** Attempt No */
            attempt_no: number;
            /** Attempts */
            attempts?: {
                [key: string]: unknown;
            }[];
            /** Available At */
            available_at: string;
            /** Available At Ms */
            available_at_ms: number;
            /**
             * Cancel Requested At
             * @description When cancellation was requested; a job waiting for review keeps it while it waits, and cancels once the review settles
             */
            cancel_requested_at: string | null;
            /** Config Revision */
            config_revision: number;
            context: components["schemas"]["ContextView"];
            /** Created At */
            created_at: string;
            /** Created At Ms */
            created_at_ms: number;
            effects: components["schemas"]["JobEffects"];
            /**
             * Engine
             * @constant
             */
            engine: "media";
            /** Error */
            error: {
                [key: string]: unknown;
            } | null;
            /** Finished At */
            finished_at: string | null;
            /** Finished At Ms */
            finished_at_ms: number | null;
            /** Job Id */
            job_id: string;
            /** Kind */
            kind: string;
            /** Native State */
            native_state: string;
            /** Owner Key */
            owner_key: string;
            /** Parent Job Id */
            parent_job_id: string | null;
            postprocess: components["schemas"]["JobPostprocess"];
            /** Priority */
            priority: number;
            /** Progress */
            progress?: {
                [key: string]: unknown;
            } | null;
            /** Queue Position */
            queue_position?: number | null;
            /** Result */
            result: {
                [key: string]: unknown;
            } | null;
            /** Revision */
            revision: number;
            /** Started At */
            started_at: string | null;
            /** Started At Ms */
            started_at_ms: number | null;
            /** State */
            state: string;
            /** Steps */
            steps?: {
                [key: string]: unknown;
            }[];
            /** Subject Ref */
            subject_ref: string;
            /** Task Id */
            task_id: string;
            /** Task Name */
            task_name: string;
            /** Task Type */
            task_type: string;
            /** Timeout Seconds */
            timeout_seconds: number;
            /** Updated At */
            updated_at: string;
            /** Updated At Ms */
            updated_at_ms: number;
            /** Version */
            version: string;
            /** Wall Duration Ms */
            wall_duration_ms: number;
        };
        /** TaskCenterRapidTask */
        TaskCenterRapidTask: {
            actions: components["schemas"]["TaskCenterActions"];
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Display Name
             * @description File name the rapid task recorded; null when it only recorded a share link
             */
            display_name: string | null;
            /**
             * Engine
             * @constant
             */
            engine: "rapid";
            /** Error Code */
            error_code: string | null;
            /** Native State */
            native_state: string;
            /** Progress Bytes */
            progress_bytes: number;
            /** Provider */
            provider: string;
            /** Task Id */
            task_id: string;
            /** Total Bytes */
            total_bytes: number;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
            /** Version */
            version: string;
        };
        /** TaskCenterSummary */
        TaskCenterSummary: {
            /** Dedup */
            dedup: components["schemas"]["DedupTasks"] | components["schemas"]["UnavailableTasks"];
            /**
             * Event Cursor
             * @description Largest event_id committed before this response was read; pass it as after_event_id to /api/media/events.
             */
            event_cursor: number;
            /** Media */
            media: components["schemas"]["CursorTasks_TaskCenterMediaJob_"] | components["schemas"]["UnavailableTasks"];
            /** Rapid */
            rapid: components["schemas"]["CursorTasks_TaskCenterRapidTask_"] | components["schemas"]["UnavailableTasks"];
            /** Warnings */
            warnings: components["schemas"]["TaskCenterWarning"][];
        };
        /** TaskCenterWarning */
        TaskCenterWarning: {
            /**
             * Code
             * @constant
             */
            code: "ENGINE_UNAVAILABLE";
            /**
             * Engine
             * @enum {string}
             */
            engine: "media" | "rapid" | "dedup";
        };
        /** TaskMapping */
        TaskMapping: {
            /** Cloud Root Id */
            cloud_root_id: string;
            /**
             * Enabled
             * @default true
             */
            enabled: boolean;
            /** Mapping Id */
            mapping_id: string;
            /** Output Root */
            output_root: string;
        };
        /** TaskPage */
        TaskPage: {
            /** Items */
            items: components["schemas"]["TaskView"][];
            /** Next Cursor */
            next_cursor: string | null;
            /** Total */
            total: number;
        };
        /** TaskPatch */
        TaskPatch: {
            /** Base Url */
            base_url?: string | null;
            /** Binding Id */
            binding_id?: string | null;
            /** Enabled */
            enabled?: boolean | null;
            /** Expected Revision */
            expected_revision: number;
            /** Name */
            name?: string | null;
            /** Path Mappings */
            path_mappings?: components["schemas"]["TaskMapping"][] | null;
            postprocess?: components["schemas"]["PostprocessConfig"] | null;
            schedule?: components["schemas"]["StrmSchedule"] | null;
            /** Task Timeout Seconds */
            task_timeout_seconds?: number | null;
        };
        /** TaskVersion */
        TaskVersion: {
            /** Expected Version */
            expected_version: string;
        };
        /** TaskView */
        TaskView: {
            /** Archived */
            archived: boolean;
            /** Definition */
            definition: components["schemas"]["AutoSaveDefinition"] | components["schemas"]["OrganizeDefinition"];
            /** Next Run At */
            next_run_at: string | null;
            /** Revision */
            revision: number;
            /** Source Configured */
            source_configured: boolean;
            /** Task Id */
            task_id: string;
        };
        /** TechnicalMetadata */
        TechnicalMetadata: {
            /** Audio Codec */
            audio_codec?: string | null;
            /** Hdr */
            hdr?: string | null;
            /** Release Source */
            release_source?: string | null;
            /** Resolution */
            resolution?: string | null;
            /** Video Codec */
            video_codec?: string | null;
        };
        /** TelegramCommandDefinition */
        TelegramCommandDefinition: {
            /** Bot Username */
            bot_username: string;
            /** Command */
            command: string;
            /** Cron */
            cron: string;
            /**
             * Enabled
             * @default true
             */
            enabled: boolean;
            /** Name */
            name: string;
            /**
             * Notify Enabled
             * @default true
             */
            notify_enabled: boolean;
            /**
             * Retry Count
             * @default 0
             */
            retry_count: number;
            /**
             * Retry Delay
             * @default 30
             */
            retry_delay: number;
            /**
             * Timeout
             * @default 60
             */
            timeout: number;
            /**
             * Timezone
             * @default Asia/Shanghai
             */
            timezone: string;
        };
        /** TelegramCommandPatch */
        TelegramCommandPatch: {
            /** Bot Username */
            bot_username?: string | null;
            /** Command */
            command?: string | null;
            /** Cron */
            cron?: string | null;
            /** Enabled */
            enabled?: boolean | null;
            /** Expected Revision */
            expected_revision: number;
            /** Name */
            name?: string | null;
            /** Notify Enabled */
            notify_enabled?: boolean | null;
            /** Retry Count */
            retry_count?: number | null;
            /** Retry Delay */
            retry_delay?: number | null;
            /** Timeout */
            timeout?: number | null;
            /** Timezone */
            timezone?: string | null;
        };
        /** TelegramCommandResolution */
        TelegramCommandResolution: {
            /** Expected Revision */
            expected_revision: number;
            /** Reason */
            reason: string;
            /**
             * Resolution
             * @enum {string}
             */
            resolution: "reply_received" | "sent_without_reply" | "not_sent";
            /** Response Received */
            response_received?: string | null;
            /** Sent Message Id */
            sent_message_id?: number | null;
        };
        /** TelegramCommandView */
        TelegramCommandView: {
            /** Archived */
            archived: boolean;
            /** Bot Username */
            bot_username: string;
            /** Command */
            command: string;
            /** Cron */
            cron: string;
            /**
             * Enabled
             * @default true
             */
            enabled: boolean;
            /** Name */
            name: string;
            /** Next Run At */
            next_run_at: string | null;
            /**
             * Notify Enabled
             * @default true
             */
            notify_enabled: boolean;
            /**
             * Retry Count
             * @default 0
             */
            retry_count: number;
            /**
             * Retry Delay
             * @default 30
             */
            retry_delay: number;
            /** Revision */
            revision: number;
            /** Task Id */
            task_id: string;
            /**
             * Timeout
             * @default 60
             */
            timeout: number;
            /**
             * Timezone
             * @default Asia/Shanghai
             */
            timezone: string;
        };
        /** TelegramConfig */
        TelegramConfig: {
            /**
             * Base Url
             * @default https://t.me/s
             */
            base_url: string;
            /**
             * Channel Concurrency
             * @default 3
             */
            channel_concurrency: number;
            /** Channels */
            channels?: components["schemas"]["Channel"][];
            /** Cloud Patterns */
            cloud_patterns?: {
                [key: string]: string;
            };
        };
        /** TelegramNotificationStatus */
        TelegramNotificationStatus: {
            /** Configured */
            configured: boolean;
            /** Enabled */
            enabled: boolean;
            /**
             * State
             * @enum {string}
             */
            state: "disabled" | "dry_run" | "unconfigured" | "ready";
        };
        /** TelegramPrivate */
        TelegramPrivate: {
            /** Api Id */
            api_id?: number | null;
            /** Credential Ref */
            credential_ref?: string | null;
            proxy?: components["schemas"]["TelegramProxy"];
            /** Session Ref */
            session_ref?: string | null;
        };
        /** TelegramProxy */
        TelegramProxy: {
            /**
             * Enabled
             * @default false
             */
            enabled: boolean;
            /** Host */
            host?: string | null;
            /** Port */
            port?: number | null;
            /**
             * Rdns
             * @default true
             */
            rdns: boolean;
            /**
             * Scheme
             * @default socks5
             * @enum {string}
             */
            scheme: "socks5" | "http";
        };
        /** Template */
        Template: {
            /**
             * Active
             * @default false
             */
            active: boolean;
            /**
             * Description
             * @default
             */
            description: string;
            /** Display Name */
            display_name?: string | null;
            /** Enabled */
            enabled: boolean;
            /** Media Type */
            media_type?: string | null;
            /** Name */
            name: string;
            /** Template */
            template: string;
            /** Type */
            type: string;
        };
        /** TemplateChange */
        TemplateChange: {
            /**
             * Action
             * @enum {string}
             */
            action: "created" | "updated" | "activated" | "deactivated" | "deleted";
            /** Created At Ms */
            created_at_ms: number;
            /** Revision */
            revision: number;
            template: components["schemas"]["NamingTemplate"] | null;
        };
        /** TemplateHistory */
        TemplateHistory: {
            /** Items */
            items: components["schemas"]["TemplateChange"][];
            /** Next Revision */
            next_revision: number | null;
        };
        /** TemplatePreview */
        TemplatePreview: {
            /** Filename */
            filename: string;
            /** Revision */
            revision: number;
        };
        /** TemplateView */
        TemplateView: {
            /** Revision */
            revision: number;
            template: components["schemas"]["NamingTemplate"];
        };
        /** TemplateWrite */
        TemplateWrite: {
            /** Expected Revision */
            expected_revision: number;
            template: components["schemas"]["NamingTemplateDefinition"];
        };
        /** TestConvertRequest */
        TestConvertRequest: {
            /** Param Mappings */
            param_mappings?: components["schemas"]["ParamMapping"][];
            /** Url */
            url: string;
            url_replace?: components["schemas"]["UrlReplace"] | null;
        };
        /** TmdbKeyword */
        TmdbKeyword: {
            /** Id */
            id: number;
            /** Name */
            name: string;
        };
        /** UnavailableTasks */
        UnavailableTasks: {
            /**
             * Available
             * @constant
             */
            available: false;
            /** Items */
            items: unknown[];
            /** Next Cursor */
            next_cursor: null;
            /** Total */
            total: null;
            /** Warnings */
            warnings: components["schemas"]["TaskCenterWarning"][];
        };
        /** UnlockBudget */
        UnlockBudget: {
            /**
             * Enabled
             * @default false
             */
            enabled: boolean;
            /**
             * Max Points Per Run
             * @default 0
             */
            max_points_per_run: number;
            /**
             * Max Unlocks Per Run
             * @default 0
             */
            max_unlocks_per_run: number;
        };
        /** UrlReplace */
        UrlReplace: {
            /**
             * Host
             * @default 127.0.0.1
             */
            host: string | null;
            /**
             * Path
             * @default
             */
            path: string | null;
            /**
             * Port
             * @default 8091
             */
            port: string | null;
            /**
             * Protocol
             * @default http
             */
            protocol: string | null;
        };
        /** ValidationBudget */
        ValidationBudget: {
            /**
             * Interval Seconds
             * @default 1
             */
            interval_seconds: number;
            /**
             * Max Attempted
             * @default 20
             */
            max_attempted: number;
            /**
             * Max Valid Discovered
             * @default 5
             */
            max_valid_discovered: number;
        };
        /** ValidationBudgetOverride */
        ValidationBudgetOverride: {
            /** Interval Seconds */
            interval_seconds?: number | null;
            /** Max Attempted */
            max_attempted?: number | null;
            /** Max Valid Discovered */
            max_valid_discovered?: number | null;
        };
        /** ValidationError */
        ValidationError: {
            /** Location */
            loc: (string | number)[];
            /** Message */
            msg: string;
            /** Error Type */
            type: string;
        };
        /** WorkerHealth */
        WorkerHealth: {
            /**
             * Active
             * @description Live worker loops: one per execution slot plus one control loop, so capacity + 1 when all run
             */
            active: number;
            /**
             * Capacity
             * @description Jobs that may execute at the same time (worker_concurrency)
             */
            capacity: number;
            /** Last Tick At */
            last_tick_at: string | null;
        };
        /** ZombieCleanupInput */
        ZombieCleanupInput: {
            /**
             * Stale Minutes
             * @default 30
             */
            stale_minutes: number;
        };
        /** ZombieCleanupResult */
        ZombieCleanupResult: {
            /** Cleaned Count */
            cleaned_count: number;
            /** Has More */
            has_more: boolean;
            /** Items */
            items: components["schemas"]["ReceiptView"][];
        };
        /** _Access */
        _Access: {
            /** Accessible */
            accessible: boolean;
            /** Reason */
            reason: string | null;
            /** Session Revision */
            session_revision: number;
        };
        /** _Account */
        _Account: {
            /** Account Generation */
            account_generation: number;
            /** Account Revision */
            account_revision: number;
            /** Expires At */
            expires_at: string | null;
            /** Masked Identity */
            masked_identity: string | null;
            /** Reason */
            reason: string | null;
            /** Scopes */
            scopes: string[];
            /**
             * State
             * @enum {string}
             */
            state: "unconfigured" | "disconnected" | "authorizing" | "ready" | "reauth_required" | "error";
        };
        /** _Analysis */
        _Analysis: {
            /** Analysis Id */
            analysis_id: string;
            /** Binding Id */
            binding_id: string;
            /** Confirmed Revision */
            confirmed_revision: number | null;
            /** Created At Ms */
            created_at_ms: number;
            /** Job Id */
            job_id: string;
            /** Mode */
            mode: ("raw" | "tmdb") | null;
            /** Organization Revision */
            organization_revision: number;
            /** Revision */
            revision: number;
            /** Root Id */
            root_id: string;
            /** Snapshot Id */
            snapshot_id: string;
            /**
             * State
             * @enum {string}
             */
            state: "pending" | "running" | "complete" | "failed";
            /** Summary */
            summary: {
                [key: string]: unknown;
            };
        };
        /** _AnalysisEpisode */
        _AnalysisEpisode: {
            /** Episode */
            episode: number;
            /** Season */
            season: number;
        };
        /** _Authorization */
        _Authorization: {
            /** Authorization Url */
            authorization_url: string;
            /** Challenge Id */
            challenge_id: string;
            /** Challenge Revision */
            challenge_revision: number;
            /** Expires At */
            expires_at: string;
        };
        /** _BatchCorrection */
        _BatchCorrection: {
            /**
             * Decision
             * @enum {string}
             */
            decision: "manual" | "review" | "ignored";
            /** Episode Map */
            episode_map?: {
                [key: string]: components["schemas"]["_AnalysisEpisode"][];
            };
            /** Episodes */
            episodes?: components["schemas"]["_AnalysisEpisode"][];
            /** Expected Revision */
            expected_revision: number;
            /** Media Type */
            media_type?: ("movie" | "tv") | null;
            selection: components["schemas"]["_Selection"];
            /** Title */
            title?: string | null;
            /** Tmdb Id */
            tmdb_id?: number | null;
        };
        /** _Binding */
        _Binding: {
            /** Account Hint */
            account_hint?: string | null;
            /** Binding Id */
            binding_id: string;
            /** Capabilities */
            capabilities: string[];
            /** Credential Revision */
            credential_revision: number;
            /**
             * Provider Id
             * @enum {string}
             */
            provider_id: "pan115" | "quark" | "uc" | "cloud189";
            /** State */
            state: string;
        };
        /** _Candidate */
        _Candidate: {
            /**
             * Access State
             * @enum {string}
             */
            access_state: "ready" | "locked" | "unsupported";
            /** Acquisition Mode */
            acquisition_mode: string | null;
            /** Candidate Id */
            candidate_id: string;
            /**
             * Decision
             * @enum {string}
             */
            decision: "accepted" | "rejected" | "review" | "unavailable";
            /** Estimated Unlock Cost */
            estimated_unlock_cost: number | null;
            media: components["schemas"]["_Media"];
            /** Provenance */
            provenance: components["schemas"]["_Provenance"][];
            /** Provider Id */
            provider_id: string | null;
            quality_decision: components["schemas"]["_Quality"];
            /** Reason Code */
            reason_code: string | null;
            /**
             * Resource Kind
             * @enum {string}
             */
            resource_kind: "share" | "magnet" | "unknown";
            /** Secret Configured */
            secret_configured: boolean;
            /** Source Hint */
            source_hint: string | null;
            /** Verification Stage */
            verification_stage: ("post_download" | "pre_transfer") | null;
        };
        /** _Challenge */
        _Challenge: {
            /** Challenge Id */
            challenge_id: string;
            /** Expires At */
            expires_at: string;
            /**
             * Method
             * @enum {string}
             */
            method: "qr" | "phone";
            /** Reason */
            reason: string | null;
            /** Retry At */
            retry_at: string | null;
            /** Revision */
            revision: number;
            /**
             * State
             * @enum {string}
             */
            state: "preparing" | "pending_scan" | "code_required" | "password_required" | "succeeded" | "expired" | "cancelled" | "failed";
        };
        /** _Channel */
        _Channel: {
            /** Channel Id */
            channel_id: string;
            /** Name */
            name: string;
            /** Username */
            username: string | null;
        };
        /** _Channels */
        _Channels: {
            /** Items */
            items: components["schemas"]["_Channel"][];
            /** Next Cursor */
            next_cursor: string | null;
            /** Total */
            total: number | null;
        };
        /** _Confirmed */
        _Confirmed: {
            /** Analysis Id */
            analysis_id: string;
            /** Confirmed Revision */
            confirmed_revision: number;
        };
        /** _Corrected */
        _Corrected: {
            /** Analysis Id */
            analysis_id: string;
            /** Items */
            items: components["schemas"]["_File"][];
            /** Revision */
            revision: number;
        };
        /** _CorrectedFile */
        _CorrectedFile: {
            /** Analysis Id */
            analysis_id: string;
            /** Analysis Revision */
            analysis_revision: number;
            /** Binding Id */
            binding_id: string;
            /** Confidence */
            confidence: number;
            /**
             * Decision
             * @enum {string}
             */
            decision: "auto" | "manual" | "review" | "ignored";
            /** Episodes */
            episodes: components["schemas"]["_AnalysisEpisode"][];
            /** Evidence */
            evidence: {
                [key: string]: unknown;
            };
            /** File Id */
            file_id: string;
            /** Group Key */
            group_key: string;
            /** Match Id */
            match_id: string;
            /**
             * Media Hint
             * @default unknown
             * @enum {string}
             */
            media_hint: "movie" | "tv" | "unknown";
            /** Media Type */
            media_type: ("movie" | "tv") | null;
            /** Metadata */
            metadata: {
                [key: string]: unknown;
            };
            /**
             * Organization State
             * @enum {string}
             */
            organization_state: "pending" | "confirmed" | "partial" | "failed" | "unknown";
            /** Organization Target */
            organization_target: {
                [key: string]: unknown;
            } | null;
            /** Relative Path */
            relative_path: string;
            /** Revision */
            revision: number;
            /** Tmdb Id */
            tmdb_id: number | null;
        };
        /** _Correction */
        _Correction: {
            /**
             * Decision
             * @enum {string}
             */
            decision: "manual" | "review" | "ignored";
            /** Episodes */
            episodes?: components["schemas"]["_AnalysisEpisode"][];
            /** Expected Revision */
            expected_revision: number;
            /** Media Type */
            media_type?: ("movie" | "tv") | null;
            /** Title */
            title?: string | null;
            /** Tmdb Id */
            tmdb_id?: number | null;
        };
        /** _Create */
        _Create: {
            /**
             * Mode
             * @enum {string}
             */
            mode: "raw" | "tmdb";
            /** Snapshot Id */
            snapshot_id: string;
        };
        /** _CredentialBody */
        _CredentialBody: {
            /** Expected Revision */
            expected_revision: number;
            secret: components["schemas"]["_CredentialFields"];
        };
        /** _CredentialFields */
        _CredentialFields: {
            /** Api Hash */
            api_hash?: string | null;
            /** Api Key */
            api_key?: string | null;
            /** App Secret */
            app_secret?: string | null;
            proxy_auth?: components["schemas"]["_ProxyAuth"] | null;
        };
        /** _CredentialResponse */
        _CredentialResponse: {
            /** Configured */
            configured: boolean;
            /** Revision */
            revision: number;
        };
        /** _DirectoryFailure */
        _DirectoryFailure: {
            /** Code */
            code: string;
            /** Parent Id */
            parent_id: string;
        };
        /** _Disconnect */
        _Disconnect: {
            /** Account Generation */
            account_generation: number;
            /** Account Revision */
            account_revision: number;
            /** Expires At */
            expires_at: string | null;
            /** Masked Identity */
            masked_identity: string | null;
            /** Reason */
            reason: string | null;
            /**
             * Remote Revocation
             * @constant
             */
            remote_revocation: "not_requested";
            /** Scopes */
            scopes: string[];
            /**
             * State
             * @enum {string}
             */
            state: "unconfigured" | "disconnected" | "authorizing" | "ready" | "reauth_required" | "error";
        };
        /** _Entry */
        _Entry: {
            /** Binding Id */
            binding_id: string;
            /** File Id */
            file_id: string;
            /** Is Dir */
            is_dir: boolean;
            /** Modified At Ms */
            modified_at_ms: number | null;
            /** Name */
            name: string;
            /** Parent Id */
            parent_id: string;
            /** Sha1 */
            sha1: string | null;
            /** Size */
            size: number;
        };
        /** _File */
        _File: {
            /** Analysis Id */
            analysis_id: string;
            /** Binding Id */
            binding_id: string;
            /** Confidence */
            confidence: number;
            /**
             * Decision
             * @enum {string}
             */
            decision: "auto" | "manual" | "review" | "ignored";
            /** Episodes */
            episodes: components["schemas"]["_AnalysisEpisode"][];
            /** Evidence */
            evidence: {
                [key: string]: unknown;
            };
            /** File Id */
            file_id: string;
            /** Group Key */
            group_key: string;
            /** Match Id */
            match_id: string;
            /**
             * Media Hint
             * @default unknown
             * @enum {string}
             */
            media_hint: "movie" | "tv" | "unknown";
            /** Media Type */
            media_type: ("movie" | "tv") | null;
            /** Metadata */
            metadata: {
                [key: string]: unknown;
            };
            /**
             * Organization State
             * @enum {string}
             */
            organization_state: "pending" | "confirmed" | "partial" | "failed" | "unknown";
            /** Organization Target */
            organization_target: {
                [key: string]: unknown;
            } | null;
            /** Relative Path */
            relative_path: string;
            /** Revision */
            revision: number;
            /** Tmdb Id */
            tmdb_id: number | null;
        };
        /** _FilePage */
        _FilePage: {
            /** Items */
            items: components["schemas"]["_File"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Organization Revision */
            organization_revision: number;
            /** Revision */
            revision: number;
            /** Total */
            total?: number | null;
        };
        /** _Filters */
        _Filters: {
            /** Decision */
            decision?: ("auto" | "manual" | "review" | "ignored") | null;
            /** Group Key */
            group_key?: string | null;
            /** Media Hint */
            media_hint?: ("movie" | "tv" | "unknown") | null;
            /** Media Type */
            media_type?: ("movie" | "tv") | null;
            /** Organization State */
            organization_state?: ("pending" | "confirmed" | "partial" | "failed" | "unknown") | null;
            /** Title */
            title?: string | null;
            /** Tmdb Id */
            tmdb_id?: number | null;
            /** Year */
            year?: number | null;
        };
        /** _Group */
        _Group: {
            /** Episode Count */
            episode_count: number;
            /** Files */
            files: number;
            /** Group Key */
            group_key: string;
            /**
             * Media Hint
             * @enum {string}
             */
            media_hint: "movie" | "tv" | "unknown";
            /** Media Type */
            media_type: ("movie" | "tv") | null;
            /** Quality Bytes */
            quality_bytes: {
                [key: string]: unknown;
            };
            /** Quality Distributions */
            quality_distributions: {
                [key: string]: unknown;
            };
            /** Seasons */
            seasons: number[];
            /** Source Directories */
            source_directories: string[];
            /** Source Directories Truncated */
            source_directories_truncated: boolean;
            /** Title */
            title: string;
            /** Tmdb Id */
            tmdb_id: number | null;
            /** Total Bytes */
            total_bytes: number;
            /** Version Files */
            version_files: number;
            /** Year */
            year: number | null;
        };
        /** _GroupPage */
        _GroupPage: {
            /** Items */
            items: components["schemas"]["_Group"][];
            /** Next Cursor */
            next_cursor?: string | null;
            /** Organization Revision */
            organization_revision: number;
            /** Revision */
            revision: number;
            /** Total */
            total?: number | null;
        };
        /** _JobReceipt */
        _JobReceipt: {
            /** Attempt No */
            attempt_no: number;
            /** Created */
            created: boolean;
            /** Job Id */
            job_id: string;
            /** Revision */
            revision: number;
            /** State */
            state: string;
        };
        /** _LatestAnalysis */
        _LatestAnalysis: {
            /** Analysis Id */
            analysis_id: string | null;
            /** Binding Id */
            binding_id: string;
            /** Job Id */
            job_id: string;
            /**
             * Mode
             * @enum {string}
             */
            mode: "raw" | "tmdb";
            /** Root Id */
            root_id: string;
            /** Snapshot Id */
            snapshot_id: string;
            /** State */
            state: string;
        };
        /** _LatestDirectory */
        _LatestDirectory: {
            analysis: components["schemas"]["_LatestAnalysis"] | null;
            organization: components["schemas"]["_LatestOrganization"] | null;
            scan: components["schemas"]["_LatestScan"] | null;
        };
        /** _LatestOrganization */
        _LatestOrganization: {
            /** Analysis Id */
            analysis_id: string;
            /** Execution Job Id */
            execution_job_id: string | null;
            /** Execution State */
            execution_state: string | null;
            /** Job Id */
            job_id: string;
            /**
             * Operation Mode
             * @enum {string}
             */
            operation_mode: "none" | "move" | "copy";
            /** Plan Id */
            plan_id: string | null;
            /** Plan State */
            plan_state: string | null;
            /** State */
            state: string;
            /** Target Root Id */
            target_root_id: string;
        };
        /** _LatestScan */
        _LatestScan: {
            /** Binding Id */
            binding_id: string;
            /** Job Id */
            job_id: string;
            /** Recursive */
            recursive: boolean | null;
            /** Root Id */
            root_id: string;
            /** Snapshot Id */
            snapshot_id: string | null;
            /** State */
            state: string;
        };
        /** _Logout */
        _Logout: {
            /**
             * Remote Logout State
             * @enum {string}
             */
            remote_logout_state: "confirmed" | "unknown" | "not_applicable";
            /** Session Revision */
            session_revision: number;
            /**
             * State
             * @constant
             */
            state: "disconnected";
        };
        /** _Media */
        _Media: {
            /** Episodes */
            episodes: components["schemas"]["_SearchEpisode"][];
            /** Quality */
            quality: {
                [key: string]: string;
            };
            /** Title */
            title: string;
            /** Year */
            year: number | null;
        };
        /** _Mutation */
        _Mutation: {
            /** Expected Revision */
            expected_revision: number;
        };
        /** _Outcome */
        _Outcome: {
            /** Channel Errors */
            channel_errors: {
                [key: string]: string;
            };
            /** Error Code */
            error_code: string | null;
            /** Hits Count */
            hits_count: number;
            /** Pages */
            pages: number;
            /** Requests */
            requests: number;
            /** Retry At */
            retry_at: string | null;
            /** Source Id */
            source_id: string;
            /**
             * Status
             * @enum {string}
             */
            status: "success" | "partial" | "failed" | "skipped" | "not_configured" | "unsupported";
            /** Truncated */
            truncated: boolean;
            /** User Entry Url */
            user_entry_url?: string | null;
        };
        /** _Page[_Candidate] */
        _Page__Candidate_: {
            /** Items */
            items: components["schemas"]["_Candidate"][];
            /** Next Cursor */
            next_cursor: string | null;
            /** Total */
            total: number | null;
        };
        /** _Page[_Source] */
        _Page__Source_: {
            /** Items */
            items: components["schemas"]["_Source"][];
            /** Next Cursor */
            next_cursor: string | null;
            /** Total */
            total: number | null;
        };
        /** _Password */
        _Password: {
            /** Expected Revision */
            expected_revision: number;
            /**
             * Password
             * Format: password
             */
            password: string;
        };
        /** _Phone */
        _Phone: {
            /** Expected Revision */
            expected_revision: number;
            /** Phone */
            phone: string;
            /**
             * Replace
             * @default false
             */
            replace: boolean;
        };
        /** _PostprocessPatch */
        _PostprocessPatch: {
            /** Emby Refresh */
            emby_refresh?: boolean | null;
            /** Notify */
            notify?: boolean | null;
        };
        /** _Provenance */
        _Provenance: {
            /** Channel Id */
            channel_id: string | null;
            /** Message Id */
            message_id: string | null;
            /** Page */
            page: number | null;
            /** Published At Ms */
            published_at_ms: number | null;
            /** Query */
            query: string | null;
            /** Source Id */
            source_id: string;
            /** Upstream Source */
            upstream_source?: string | null;
        };
        /** _ProxyAuth */
        _ProxyAuth: {
            /** Password */
            password: string;
            /** Username */
            username: string;
        };
        /** _QrChallenge */
        _QrChallenge: {
            /** Challenge Id */
            challenge_id: string;
            /** Expires At */
            expires_at: string;
            /**
             * Method
             * @enum {string}
             */
            method: "qr" | "phone";
            /**
             * Qr Code
             * @description Scannable PNG data URI while the login challenge is pending.
             */
            qr_code?: string | null;
            /** Qr Uri */
            qr_uri?: string | null;
            /** Reason */
            reason: string | null;
            /** Retry At */
            retry_at: string | null;
            /** Revision */
            revision: number;
            /**
             * State
             * @enum {string}
             */
            state: "preparing" | "pending_scan" | "code_required" | "password_required" | "succeeded" | "expired" | "cancelled" | "failed";
        };
        /** _Quality */
        _Quality: {
            /** Allowed */
            allowed: boolean;
            /** Policy Revision */
            policy_revision: number;
            /** Rank Components */
            rank_components: {
                [key: string]: number | null;
            };
            /** Reason Codes */
            reason_codes: string[];
        };
        /** _Re0Confirm */
        _Re0Confirm: {
            /** Challenge Id */
            challenge_id: string;
            /** Code */
            code: string;
            /** Expected Revision */
            expected_revision: number;
            /** State */
            state: string;
        };
        /** _Request */
        _Request: {
            /** Expected Revision */
            expected_revision: number;
        };
        /** _Revision */
        _Revision: {
            /** Expected Revision */
            expected_revision: number;
        };
        /** _RevokeBody */
        _RevokeBody: {
            /** Expected Revision */
            expected_revision: number;
            /** Secret Ref */
            secret_ref: string;
        };
        /** _Scan */
        _Scan: {
            /** Binding Id */
            binding_id: string;
            /**
             * Recursive
             * @default true
             */
            recursive: boolean;
            /** Root Id */
            root_id: string;
        };
        /** _SchedulePatch */
        _SchedulePatch: {
            /** Cron */
            cron?: string | null;
            /** Enabled */
            enabled?: boolean | null;
            /** Timezone */
            timezone?: string | null;
        };
        /** _Scope */
        _Scope: {
            /** Filters */
            filters: {
                [key: string]: unknown;
            };
            /** Recursive */
            recursive: boolean;
            /** Root Id */
            root_id: string;
            /** Rules Version */
            rules_version: number;
        };
        /** _SearchEpisode */
        _SearchEpisode: {
            /** Episode */
            episode: number;
            /** Media Type */
            media_type: string;
            /** Season */
            season: number;
            /** Tmdb Id */
            tmdb_id: number;
        };
        /** _Selection */
        _Selection: {
            filter?: components["schemas"]["_Filters"] | null;
            /** Group Keys */
            group_keys?: string[] | null;
            /** Match Ids */
            match_ids?: string[] | null;
            /** Organization Revision */
            organization_revision?: number | null;
        };
        /** _Session */
        _Session: {
            /** Login Methods */
            login_methods: ("qr" | "phone")[];
            /** Masked Identity */
            masked_identity: string | null;
            /** Reason */
            reason: string | null;
            /** Retry At */
            retry_at: string | null;
            /** Session Revision */
            session_revision: number;
            /**
             * State
             * @enum {string}
             */
            state: "unconfigured" | "disconnected" | "ready" | "revoked" | "error";
        };
        /** _Snapshot */
        _Snapshot: {
            /** Binding Id */
            binding_id: string;
            /** Complete */
            complete: boolean;
            /** Created At Ms */
            created_at_ms: number;
            /** Discovered Dirs */
            discovered_dirs: number;
            /** Discovered Files */
            discovered_files: number;
            /** Failed Directories */
            failed_directories: components["schemas"]["_DirectoryFailure"][];
            /** Failure Count */
            failure_count: number;
            /** Finished At Ms */
            finished_at_ms: number | null;
            /** Job Id */
            job_id: string;
            /** Revision */
            revision: number;
            /** Root Id */
            root_id: string;
            scope: components["schemas"]["_Scope"];
            /** Snapshot Id */
            snapshot_id: string;
            /**
             * State
             * @enum {string}
             */
            state: "scanning" | "complete" | "incomplete" | "cancelled";
            /** Unstable Directory Count */
            unstable_directory_count: number;
        };
        /** _SnapshotEntry */
        _SnapshotEntry: {
            /** Binding Id */
            binding_id: string;
            /** Extension */
            extension: string | null;
            /** File Id */
            file_id: string;
            /** Is Dir */
            is_dir: boolean;
            /** Modified At Ms */
            modified_at_ms: number | null;
            /** Name */
            name: string;
            /** Parent Id */
            parent_id: string;
            /** Relative Path */
            relative_path: string;
            /** Sha1 */
            sha1: string | null;
            /** Size */
            size: number;
        };
        /** _Source */
        _Source: {
            /** Access Mode */
            access_mode?: ("api" | "web" | "telegram_bot") | null;
            /** Actions */
            actions: string[];
            /** Available */
            available: boolean;
            /** Credentials Required */
            credentials_required: boolean;
            /** Enabled */
            enabled: boolean;
            /** Id */
            id: string;
            /** In Plan */
            in_plan: boolean;
            /** Order */
            order: number | null;
            /** Reason */
            reason: string | null;
            /** Resource Kinds */
            resource_kinds: ("share" | "magnet" | "unknown")[];
            /** Supports Keywords */
            supports_keywords: boolean;
            /** Supports Pagination */
            supports_pagination: boolean;
            /** Supports Tmdb Id */
            supports_tmdb_id: boolean;
            /** Unlock Ready */
            unlock_ready: boolean;
            /** User Entry Url */
            user_entry_url?: string | null;
        };
        /** _Start */
        _Start: {
            /** Expected Revision */
            expected_revision: number;
            /**
             * Replace
             * @default false
             */
            replace: boolean;
        };
        /** _Summary */
        _Summary: {
            /** Complete */
            complete: boolean;
            /** Counts */
            counts: {
                [key: string]: number;
            };
            /** Effective Sources */
            effective_sources: string[];
            /** Enable Rapid */
            enable_rapid: boolean;
            /** Expires At */
            expires_at: string | null;
            /** Job State */
            job_state: string;
            /** Policy Revision */
            policy_revision: number | null;
            /** Search Status */
            search_status: ("success" | "partial" | "failed" | "not_configured" | "unsupported") | null;
            /**
             * Selection Status
             * @enum {string}
             */
            selection_status: "pending" | "complete" | "partial" | "failed";
            /** Source Outcomes */
            source_outcomes: components["schemas"]["_Outcome"][];
            /** Truncated */
            truncated: boolean;
        };
        /** _TelegramConfirm */
        _TelegramConfirm: {
            /** Challenge Id */
            challenge_id: string;
            /**
             * Code
             * Format: password
             */
            code: string;
            /** Expected Revision */
            expected_revision: number;
        };
        /** _Verify */
        _Verify: Record<string, never>;
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export type operations = Record<string, never>;
