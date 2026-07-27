// features/rapid/types.ts —— 网盘秒传任务监控类型
// 后端：services/netdisk_rapid/models.py（RapidTaskView / RapidBatchView）
// 接口：admin/routes_netdisk_rapid.py，挂在 /api/netdisk-rapid（注意：不带 /admin 前缀）

// ============ 状态枚举（与后端 TaskStatus 对齐，共 18 态） ============

export type TaskStatus =
  | 'pending'
  | 'detecting'
  | 'probing_native'
  | 'receiving'
  | 'resolving_openlist'
  | 'preflighting'
  | 'hashing'
  | 'rapiding'
  | 'uploading'
  | 'moving'
  | 'cancel_requested'
  | 'awaiting_confirmation'
  | 'success'
  | 'failed'
  | 'skipped'
  | 'cancelled'
  | 'cleaning'
  | 'cleaned'

export type SourceType =
  | 'share_url'
  | 'openlist_path'
  | 'openlist_directory'
  | 'openlist_share'
  | 'dynamic_share'
export type TargetType = '115_normal' | '115_open'

export type BatchStatus =
  | 'pending'
  | 'running'
  | 'success'
  | 'partial_success'
  | 'failed'
  | 'cancel_requested'
  | 'cancelled'

export type BatchExpansionStatus = 'pending' | 'running' | 'completed' | 'failed'

// ============ 视图模型（jsonable_encoder 序列化，datetime → ISO 字符串） ============

export interface RapidTaskView {
  task_id: string
  batch_id: string | null
  parent_task_id: string | null
  source_type: SourceType | string
  provider: string
  source_identity: string
  source_path: string
  target_type: TargetType
  target_cid: string
  status: TaskStatus | string
  transfer_mode: string | null
  material_mode: string | null
  source_stage: string | null
  progress_bytes: number
  total_bytes: number
  error_code: string | null
  error_message: string | null
  pending_reason: string | null
  pending_name: string | null
  created_at: string
  updated_at: string
}

export interface RapidBatchView {
  batch_id: string
  status: BatchStatus | string
  expansion_status: BatchExpansionStatus
  total_count: number | null
  discovered_count: number
  runnable_count: number
  success_count: number
  failed_count: number
  skipped_count: number
  running_count: number
  cancelled_count: number
  total_bytes: number
  processed_bytes: number
  created_at: string
  updated_at: string
  target_results: Record<string, TargetResultView> | null
}

export interface TargetResultView {
  target_type: TargetType
  target_cid: string
  status: string
  task_id: string | null
  error_code: string | null
  error_message: string | null
}

export interface RapidAttemptView {
  transfer_mode: string
  phase: string | null
  material_mode: string
  source_stage: string
  reason: string | null
  error_code: string | null
  error_message: string | null
  run_no: number
  created_at: string
}

export interface RapidTaskPage {
  items: RapidTaskView[]
  next_cursor: string | null
}

export interface RapidSubmitReceipt {
  task_id: string
  kind: 'task'
  status: 'pending'
  accepted_at: string
}

export interface RapidTaskDeleteResult {
  task_id: string
  deleted: true
}

export interface RapidBatchSubmitReceipt {
  batch_id: string
  kind: 'batch'
  status: 'pending'
  expansion_status: 'pending'
  total_count: number | null
  discovered_count: number
  accepted_at: string
}

export type RapidCreateReceipt = RapidSubmitReceipt | RapidBatchSubmitReceipt

export type RapidOpenListCapabilityMode = 'discovered' | 'legacy_create_probe'
export type RapidProviderCapabilityStatus = 'ready' | 'not_configured' | 'unsupported' | 'legacy'

export interface RapidProviderCapability {
  provider: string
  label: string
  status: RapidProviderCapabilityStatus
  message: string | null
}

export interface RapidOpenListCapabilities {
  mode: RapidOpenListCapabilityMode
  checked_at: string
  providers: RapidProviderCapability[]
}

// ============ 列表筛选 ============

export type StatusFilter = 'all' | 'running' | 'failed' | 'success'

// ============ 媒体信息装饰（POST /media/resolve，纯展示） ============

export interface RapidMediaInfo {
  matched: boolean
  // movie / tv：影视（matched=false 时表示按文件名猜的类型）；file：非视频文件
  kind: 'movie' | 'tv' | 'file'
  title: string | null
  year: number | null
  rating: number | null
  poster_url: string | null
  backdrop_url: string | null
}

export interface RapidMediaResolvePage {
  items: Record<string, RapidMediaInfo>
}

// ============ 错误码 → 中文映射（未命中回退后端 message） ============

export const ERROR_MESSAGES: Record<string, string> = {
  NETDISK_RAPID_DISABLED: '秒传功能已禁用',
  NETDISK_RAPID_RUNTIME_UNAVAILABLE: '秒传运行时尚未就绪',
  TASK_NOT_FOUND: '任务不存在',
  BATCH_NOT_FOUND: '批量任务不存在',
  TASK_RETRY_NOT_ALLOWED: '当前状态不可重试',
  TASK_ALREADY_RUNNING: '任务正在运行中',
  TASK_NOT_AWAITING_CONFIRMATION: '当前任务不需要确认',
  TASK_DELETE_NOT_ALLOWED: '只能删除独立失败任务',
  SOURCE_UNSUPPORTED_PROVIDER: '不支持的网盘来源',
  SOURCE_SHARE_PARSE_FAILED: '分享链接解析失败',
  SOURCE_IS_DIRECTORY: '来源是目录，非单文件',
  SOURCE_URL_BLOCKED: '来源地址被安全策略拦截',
  TARGET_RAPID_MISS: '目标平台秒传未命中',
  DIRECT_LINK_AVAILABLE_NOT_TRANSFERRED: '已取得源文件直链，但尚未在目标网盘创建文件',
  SOURCE_HASH_UNAVAILABLE: '来源没有可用哈希，无法执行秒传',
  SOURCE_HYBRID_SIZE_LIMIT: '文件超过允许的哈希计算大小',
  UPLOAD_FALLBACK_FAILED: '真实上传失败',
  UPLOAD_FALLBACK_TIMEOUT: '真实上传超时',
  OPENLIST_PROVIDER_NOT_CONFIGURED: '请在 PowerList 配置对应网盘驱动',
  OPENLIST_CAPABILITY_CHECK_FAILED: 'PowerList 能力检测失败',
  OPENLIST_AUTH_FAILED: 'PowerList Token 无效或权限不足',
  OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED: 'PowerList 临时存储创建失败',
  OPENLIST_RESPONSE_INVALID: 'PowerList 响应异常',
}

export function translateError(code: string | null | undefined, message?: string | null): string {
  if (code && ERROR_MESSAGES[code]) return ERROR_MESSAGES[code]
  return message || '操作失败'
}
