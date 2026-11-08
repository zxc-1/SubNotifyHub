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
  | 'provider_share_entry'
  | 'provider_share_directory'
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
  /** 全量任务按状态计数，不受 status / cursor / limit 影响 */
  status_counts?: Record<string, number>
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

export interface RapidLoginMethod {
  method: 'qr'
  label: string
}

export interface RapidProviderCapability {
  provider: string
  provider_id: string
  label: string
  configured: boolean
  fields: string[]
  // 来源支持的引导登录方式（如 App 扫码）；/sources 与旧后端没有该字段。
  login_methods?: RapidLoginMethod[]
}

export type RapidLoginStatus =
  | 'pending'
  | 'scanned'
  | 'authorized'
  | 'expired'
  | 'failed'
  | 'cancelled'

// 扫码登录会话视图：凭据由服务端直接写入，这里只有状态，没有任何凭据。
export interface RapidLoginSessionView {
  session_id: string
  provider_id: string
  method: 'qr'
  status: RapidLoginStatus
  message: string | null
  expires_at: string
  configured: boolean
  // 仅 start 返回：服务端生成的二维码 data URI。
  qr_image?: string
}

export interface RapidSourceCapabilities {
  mode: 'native'
  checked_at: string
  providers: RapidProviderCapability[]
}

export interface RapidSourceConfigResult {
  provider_id: string
  configured: boolean
  revision: number
}

export interface RapidShareEntry {
  name: string
  size: number
  is_dir: boolean
  ref: string
}

export interface RapidShareListing {
  entries: RapidShareEntry[]
  total: number
}

export interface RapidShareListInput {
  raw_url: string
  password?: string
  cid?: string
}

export interface RapidShareSelectionInput {
  raw_url: string
  password?: string
  refs: string[]
  target_cid: string
  target_type: '115_normal'
  directory?: boolean
}

export type RapidShareSelectionReceipt = RapidSubmitReceipt[] | RapidBatchSubmitReceipt

// ============ 列表筛选 ============

export type StatusFilter = 'all' | 'running' | 'waiting' | 'failed' | 'success'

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
  TARGET_UPLOAD_OUTCOME_UNKNOWN: '上传回执未知，请保留任务并核验目标文件',
  OPENLIST_RETIRED: '旧传输入口已停用，请重新提交分享链接',
  TARGET_TYPE_RETIRED: '当前目标已停用，请使用 115 Cookie',
  CREDENTIAL_KEY_MISSING: '来源凭据加密密钥不可用',
  CREDENTIAL_DECRYPT_FAILED: '来源凭据无法解密',
  SPOOL_QUOTA_EXCEEDED: '本地缓存已达上限，请调大 Rapid 设置里的缓存上限或等待其它任务完成',
  SPOOL_DISK_SPACE_LOW: '磁盘剩余空间低于预留值，请清理磁盘或调小预留空间',
  DIRECT_LINK_AVAILABLE_NOT_TRANSFERRED: '已取得源文件直链，但尚未在目标网盘创建文件',
  SOURCE_HASH_UNAVAILABLE: '来源没有可用哈希，无法执行秒传',
  SOURCE_HYBRID_SIZE_LIMIT: '文件超过允许的哈希计算大小',
  UPLOAD_FALLBACK_FAILED: '真实上传失败',
  UPLOAD_FALLBACK_TIMEOUT: '真实上传超时',
  OPENLIST_PROVIDER_NOT_CONFIGURED: '历史任务的来源未配置，请重新提交分享链接',
  OPENLIST_CAPABILITY_CHECK_FAILED: '历史任务的来源能力检测失败',
  OPENLIST_AUTH_FAILED: '历史任务的来源授权失败',
  OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED: '历史任务的临时来源创建失败',
  OPENLIST_RESPONSE_INVALID: '历史任务的来源响应异常',
  // 凭据与来源网盘的常见失败：后端只给英文原因，这里说清是哪一方出了问题
  TARGET_AUTH_MISSING: '115 Cookie 未填写或已失效',
  NATIVE_ACCOUNT_UNAVAILABLE: '没有可用的来源网盘账号，请先登录这个来源',
  NATIVE_AUTH_REQUIRED: '来源网盘登录已失效，请重新登录这个来源',
  NATIVE_PROVIDER_UNAVAILABLE: '来源网盘暂时连不上，请稍后重试',
  NATIVE_PROVIDER_UPSTREAM_FAILED: '来源网盘服务出错，请稍后重试',
  NATIVE_PROVIDER_RATE_LIMITED: '来源网盘限制了请求频率，请稍后重试',
  NATIVE_PROVIDER_RESPONSE_INVALID: '来源网盘返回了无法识别的数据，请稍后重试',
  NATIVE_SOURCE_RESPONSE_INVALID: '来源网盘返回了无法识别的数据，请稍后重试',
  NATIVE_CAPTCHA_REQUIRED: '来源网盘要求输入验证码，暂时无法自动处理，请稍后重试',
  NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE: '没有拿到源文件的下载地址，请稍后重试',
  NATIVE_SOURCE_METADATA_CHANGED: '分享里的文件已经变了，请重新提交分享链接',
  NATIVE_SELECTION_LOCATOR_NOT_FOUND: '分享里找不到所选文件，请重新选择后提交',
  TARGET_UPLOAD_VERIFY_FAILED: '115 上的文件核验没有通过，请到 115 确认文件是否完整',
}

export function translateError(code: string | null | undefined, message?: string | null): string {
  if (code && ERROR_MESSAGES[code]) return ERROR_MESSAGES[code]
  return message || '操作失败'
}
