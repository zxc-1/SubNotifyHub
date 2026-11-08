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
  // 下面这些码同样会写进任务、尝试记录或接口错误；没有中文时页面只能显示笼统的「任务处理失败」
  // 115 一侧
  TARGET_AUTH_FAILED: '115 拒绝了请求，请检查 115 Cookie 是否已失效',
  TARGET_RATE_LIMITED: '115 限制了请求频率，请稍后重试',
  TARGET_RAPID_UPSTREAM_FAILED: '115 秒传接口返回失败，请稍后重试',
  TARGET_RAPID_RESPONSE_INVALID: '115 返回了无法识别的数据，请稍后重试',
  TARGET_RAPID_MISSING_TARGET_FILE_ID: '115 秒传回执不完整，请到 115 确认文件是否已生成',
  TARGET_RAPID_RECEIPT_INVALID: '115 秒传回执不完整，请到 115 确认文件是否已生成',
  TARGET_RAPID_ATTEMPT_FAILED: '115 秒传没有成功，请稍后重试',
  TARGET_RAPID_SOURCE_UNAVAILABLE: '来源没有可用哈希，无法执行秒传',
  TARGET_SIGN_CHECK_REQUIRED_BUT_RANGE_UNAVAILABLE: '115 要求校验文件片段，但读不到源文件内容',
  TARGET_UPLOAD_RESPONSE_INVALID: '115 上传接口返回的数据不完整，请稍后重试',
  TARGET_UPLOAD_INTERRUPTED: '上传到 115 时中断了，重试会接着上传',
  TARGET_UPLOAD_SOURCE_NOT_SEEKABLE: '本机没有可用的源文件缓存，无法上传到 115，请重试',
  TARGET_UPLOAD_TOKEN_UNAVAILABLE: '没拿到 115 的上传凭证，请稍后重试',
  TARGET_UPLOAD_CHECKPOINT_INVALID: '上传进度记录已失效，请重新提交分享链接',
  TARGET_UPLOAD_CANCEL_FAILED: '没能撤销 115 上未完成的上传',
  TARGET_UPLOAD_CANCEL_UNAVAILABLE: '没能撤销 115 上未完成的上传',
  // 从来源网盘读取内容
  SOURCE_LINK_AUTH_FAILED: '来源网盘拒绝了下载请求，请稍后重试',
  SOURCE_LINK_NOT_FOUND: '来源网盘上找不到这个文件，请确认分享是否还有效',
  SOURCE_RANGE_UPSTREAM_FAILED: '来源网盘服务出错，请稍后重试',
  SOURCE_RANGE_UNAVAILABLE: '读取源文件内容失败，请稍后重试',
  SOURCE_RANGE_INVALID: '读取源文件内容失败，请稍后重试',
  SOURCE_CONTENT_RANGE_INVALID: '来源网盘返回的文件内容和请求的不一致，请稍后重试',
  SOURCE_RANGE_LENGTH_MISMATCH: '读到的源文件内容长度不对，请稍后重试',
  PROOF_RANGE_PARSE_FAILED: '115 要求的校验片段无法读取，请稍后重试',
  SOURCE_HASH_MISMATCH: '下载到的文件和来源记录的哈希不一致，请重试',
  // 本机缓存
  SPOOL_READY_INVALID: '本机缓存的源文件没有通过校验，请重试',
  SPOOL_PATH_UNSAFE: '本机缓存目录状态异常，请检查缓存目录的权限和内容',
  SPOOL_SIZE_MISMATCH: '下载到本机的文件大小和来源不一致，请重试',
  SPOOL_CLEANUP_PENDING: '本机缓存文件暂未清理',
  NATIVE_SOURCE_CLEANUP_PENDING: '来源网盘里的临时转存文件暂未清理',
  // 来源网盘与分享
  NATIVE_LOCATOR_INVALID: '任务里记录的来源文件位置不完整，请重新提交分享链接',
  NATIVE_SOURCE_NOT_FILE: '来源是目录，非单文件',
  NATIVE_SOURCE_METADATA_INVALID: '来源网盘返回的文件信息不完整，请稍后重试',
  NATIVE_SOURCE_NAME_INVALID: '来源文件名为空、过长或含有不允许的字符，无法转存',
  NATIVE_RESPONSE_INVALID: '来源网盘返回了无法识别的数据，请稍后重试',
  NATIVE_DOWNLOAD_HOST_REJECTED: '来源地址被安全策略拦截',
  NATIVE_DOWNLOAD_LOGIN_REQUIRED: '来源网盘要求登录或付费后才能下载这个文件',
  SOURCE_SHARE_TRAFFIC_EXHAUSTED: '分享方的提取流量不足，请联系分享方补足后重试',
  NATIVE_SHARE_TOKEN_EXPIRED: '分享的访问凭证已过期，请稍后重试',
  SOURCE_SHARE_PASSWORD_INVALID: '分享提取码不对，请检查后重新提交',
  NATIVE_SHARE_CONTRACT_UNAVAILABLE: '这个来源暂不支持转存分享里的文件',
  QUARK_SHARE_EXPIRED: '分享不存在或已失效',
  QUARK_SHARE_PASSWORD_INVALID: '分享提取码不对，请检查后重新提交',
  QUARK_SHARE_RATE_LIMITED: '来源网盘限制了请求频率，请稍后重试',
  QUARK_SHARE_NETWORK_FAILED: '来源网盘暂时连不上，请稍后重试',
  QUARK_SHARE_RESPONSE_INVALID: '来源网盘的分享接口返回异常，请稍后重试',
  QUARK_DOWNLOAD_LINK_INVALID: '没有拿到源文件的下载地址，请稍后重试',
  QUARK_SAVE_OUTCOME_UNKNOWN: '转存到来源网盘的结果未知，请到来源网盘核验临时目录',
  QUARK_SAVE_TASK_INVALID: '来源网盘的转存任务没有返回可核验的文件，请稍后重试',
  QUARK_SAVE_TASK_PENDING: '来源网盘的转存任务还在处理中，请稍后重试',
  QUARK_TEMP_FOLDER_CREATE_FAILED: '没能在来源网盘创建临时目录，请稍后重试',
  // 来源网盘里的临时转存
  NATIVE_TEMP_RESOURCE_CONFIG_REQUIRED:
    '来源网盘的临时目录没有设置好，请在来源配置里填写专用的临时目录',
  NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED:
    '来源网盘上次转存或删除的结果还没核验，为免重复操作已暂停，请到来源网盘核验临时目录',
  NATIVE_TEMP_RESOURCE_NOT_OWNED: '来源网盘的临时转存和任务记录对不上，请重新提交分享链接',
  NATIVE_TEMP_RESOURCE_INVALID: '临时转存记录不完整，请重新提交分享链接',
  NATIVE_TEMP_RESOURCE_NOT_FOUND: '找不到来源网盘里的临时转存文件，请重新提交分享链接',
  NATIVE_TEMP_RESOURCE_CONFLICT: '来源网盘临时目录里有冲突的文件，请清理临时目录后重试',
  NATIVE_TEMP_RESOURCE_CREATE_IN_PROGRESS: '来源网盘的临时转存还没完成，请稍后重试',
  NATIVE_TEMP_RESOURCE_STORE_UNAVAILABLE: '本机的临时转存记录暂时不可用，请稍后重试',
  // 来源网盘账号
  NATIVE_CREDENTIAL_REFRESH_CONFLICT: '来源网盘账号的登录状态正在刷新或待恢复，请稍后重试',
  NATIVE_CREDENTIAL_REFRESH_PERSIST_FAILED: '来源网盘的新登录状态没能保存，请重新登录这个来源',
  NATIVE_CREDENTIAL_REFRESH_OWNER_MISSING: '来源网盘登录信息没有关联账号，请重新登录这个来源',
  ACCOUNT_PRINCIPAL_MISMATCH: '来源网盘登录的不是原来的账号，请重新登录这个来源',
  // 任务本身
  TASK_SECRET_UNAVAILABLE: '保存分享提取码的服务暂时不可用，请稍后重试',
  TASK_SECRET_EXPIRED: '任务保存的分享提取码已过期，请重新提交分享链接',
  TASK_SECRET_NOT_FOUND: '找不到任务保存的分享提取码，请重新提交分享链接',
  TASK_SECRET_OWNER_MISMATCH: '分享提取码和任务对不上，请重新提交分享链接',
  TASK_SECRET_UNAVAILABLE_AFTER_RESTART: '服务重启后分享提取码已失效，请重新提交分享链接',
  TASK_RETRY_ENQUEUE_FAILED: '重试没能排进执行队列，请稍后再试',
  TASK_SUBMIT_FAILED: '任务没能排进执行队列，请重试',
  NATIVE_TRANSFER_CANCELLED: '任务已取消',
  NATIVE_PROVIDER_NOT_IMPLEMENTED: '不支持的网盘来源',
  SOURCE_TYPE_UNSUPPORTED: '这类来源已不再支持，请重新提交分享链接',
  OPENLIST_FROZEN: '旧传输入口已停用，请重新提交分享链接',
  // 接口直接返回的错误（提示框或表单显示）
  TASK_SECRET_REQUIRED: '需要重新输入分享提取码，请重新提交分享链接',
  TASK_RETRY_CONFLICT: '任务状态刚刚变了，请刷新后再试',
  BATCH_RETRY_NOT_ALLOWED: '当前批量任务状态不可重试',
  BATCH_ALREADY_RUNNING: '批量任务正在运行中',
  RAPID_TARGETS_REQUIRED: '没有选中要转存的文件或保存位置',
  RAPID_TARGET_DUPLICATED: '同一个保存位置选了两次，请去掉重复的',
  RAPID_MULTI_TARGET_SOURCE_UNSUPPORTED: '每次提交只能保存到一个 115 Cookie 目标',
  NATIVE_SELECTION_PREVIEW_UNSUPPORTED: '这个来源暂不支持预览所选内容',
  SOURCE_SHARE_TYPE_UNSUPPORTED: '暂不支持阿里云盘快传链接，请使用普通分享链接',
  LOGIN_METHOD_UNSUPPORTED: '这个来源不支持这种登录方式',
  LOGIN_SESSION_NOT_FOUND: '登录会话已结束，请重新开始登录',
  LOGIN_QR_RENDER_UNAVAILABLE: '服务端没有安装二维码组件，无法显示登录二维码',
  CREDENTIAL_FIELDS_INVALID: '来源登录信息填写有误，请检查后重新保存',
  CREDENTIAL_REVISION_CONFLICT: '来源登录信息刚被修改过，请刷新后重新保存',
}

export function translateError(code: string | null | undefined, message?: string | null): string {
  if (code && ERROR_MESSAGES[code]) return ERROR_MESSAGES[code]
  return message || '操作失败'
}
