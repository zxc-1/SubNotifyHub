// api/media/errors.ts —— 原生媒体后端错误码 → 界面文案和处理动作（API 规格 §8）
// 动作只决定界面给什么按钮：refresh 重新读取对象，repreview / rescan 重新生成计划或快照，
// show_evidence 只展示已知证据（结果未知的写入不能重发），unavailable 整页或整块显示不可用原因。
import { AbortError, ApiError, NetworkError, TimeoutError } from '@/api/errors'
import { WriteOutcomeUnknownError } from './request'

export type MediaErrorAction =
  | 'fix_fields'
  | 'refresh'
  | 'open_existing'
  | 'repreview'
  | 'rescan'
  | 'review_analysis'
  | 'new_profile'
  | 'show_evidence'
  | 'unavailable'
  | 'fix_credentials'
  | 'free_space'
  | 'wait'
  | 'relogin'
  | 'retry'
  | 'check_later'
  | 'none'

export interface FieldError {
  path: string
  message: string
}

export interface MediaErrorView {
  code: string | null
  status: number | null
  title: string
  message: string
  action: MediaErrorAction
  fields: FieldError[]
  existingId: string | null
  retryAfterSeconds: number | null
  traceId: string | null
}

const DEFAULT_RETRY_AFTER_SECONDS = 30

const BY_CODE: Record<string, [title: string, action: MediaErrorAction]> = {
  VALIDATION_ERROR: ['填写的内容不符合要求', 'fix_fields'],
  PATH_OUTSIDE_ALLOWED_ROOT: ['目录不在允许的范围内', 'fix_fields'],
  NOT_FOUND: ['对象不存在或已被删除', 'refresh'],
  IDEMPOTENCY_CONFLICT: ['和之前的同一次操作内容不一致', 'refresh'],
  REVISION_CONFLICT: ['已被其他操作修改', 'refresh'],
  ACTION_NOT_SUPPORTED: ['当前状态下不能这样操作', 'refresh'],
  INVALID_STATE: ['当前状态下不能这样操作', 'refresh'],
  EVENT_CURSOR_EXPIRED: ['实时更新断开太久', 'refresh'],
  SUBSCRIPTION_EXISTS: ['已经有同样的订阅', 'open_existing'],
  JOB_ALREADY_ACTIVE: ['已经有任务在跑', 'open_existing'],
  PLAN_STALE: ['计划已过期，要重新生成', 'repreview'],
  PLAN_CONFLICT: ['计划有冲突，要调整后重新生成', 'repreview'],
  PATH_CONFLICT: ['目标位置有冲突，要调整后重新生成', 'repreview'],
  SEARCH_CONFIG_CONFLICT: ['配置已变化，要重新预览', 'repreview'],
  SCAN_INCOMPLETE: ['目录没有读完整，要重新扫描', 'rescan'],
  SOURCE_CHANGED: ['源文件已变化，要重新扫描', 'rescan'],
  SCAN_SCOPE_MISMATCH: ['快照没有覆盖这个范围', 'new_profile'],
  PROFILE_REQUIRES_NEW: ['已有产物，这几项改不了，要新建配置', 'new_profile'],
  ANALYSIS_REVIEW_REQUIRED: ['要先确认分析结果', 'review_analysis'],
  ACCOUNT_IDENTITY_CHANGED: ['网盘账号身份变了', 'fix_credentials'],
  CREDENTIAL_UNAVAILABLE: ['凭据不可用', 'fix_credentials'],
  MEDIA_KEY_MISSING: ['密钥环缺失', 'fix_credentials'],
  TARGET_SPACE_LOW: ['目标网盘剩余空间不足', 'free_space'],
  TARGET_SPACE_UNKNOWN: ['读不到目标网盘的剩余空间', 'check_later'],
  SEARCH_RESULT_NOT_READY: ['搜索还没跑完', 'wait'],
  TELEGRAM_LOGIN_INVALID: ['Telegram 登录无效', 'relogin'],
  TELEGRAM_CHALLENGE_EXPIRED: ['Telegram 登录已过期', 'relogin'],
  NOTIFICATION_RECEIPT_UNSUPPORTED: ['这个通知渠道不支持跟踪送达', 'unavailable'],
  EMBY_UNCONFIGURED: ['还没配置 Emby 地址和 API Key', 'fix_credentials'],
  EMBY_SYNC_FAILED: ['同步 Emby 失败', 'retry'],
  RAPID_DISABLED: ['秒传没有启用', 'unavailable'],
  UPSTREAM_ERROR: ['上游服务没有完成请求', 'retry'],
  PLAYBACK_UNAVAILABLE: ['播放暂时不可用', 'retry'],
  // 后台任务记在 Job.error 里的（API 规格第 8 节末尾）：读任务时出现，不是 HTTP 错误
  TASK_TIMEOUT: ['运行超时', 'retry'],
  STRM_MAPPING_FAILED: ['有映射没生成成功', 'retry'],
  STRM_MAPPING_PENDING: ['有映射在等人处理', 'check_later'],
}

const FIELD_MESSAGES: Record<string, string> = {
  missing: '必填',
  string_too_short: '太短',
  string_too_long: '太长',
  too_short: '太少',
  too_long: '太多',
  greater_than: '太小',
  greater_than_equal: '低于下限',
  less_than: '太大',
  less_than_equal: '超过上限',
  int_parsing: '要填整数',
  int_type: '要填整数',
  int_from_float: '要填整数',
  float_parsing: '要填数字',
  float_type: '要填数字',
  bool_parsing: '要选是或否',
  bool_type: '要选是或否',
  literal_error: '不是可选的值',
  enum: '不是可选的值',
  extra_forbidden: '后端不认识这个字段',
  url_parsing: '不是有效的地址',
  string_pattern_mismatch: '格式不对',
}

/** 错误码在表里的说法（订阅的上次结果、批量结果的原因也是错误码）；表里没有就是 null */
export function codeTitle(code: string): string | null {
  return BY_CODE[code]?.[0] ?? null
}

/** 一行话说清错误：表里的说法，后端给了更具体的说明就接在后面 */
export function errorLine(err: unknown): string {
  const view = describeMediaError(err)
  return view.message && view.message !== view.title ? `${view.title}：${view.message}` : view.title
}

export function describeMediaError(err: unknown): MediaErrorView {
  if (err instanceof WriteOutcomeUnknownError) {
    return view({
      title: '没收到结果',
      message: `「${err.intent.description}」已经发出，但没收到结果，不确定是否已经生效。可以用同一个请求再试一次，后端会返回第一次的结果。`,
      action: 'check_later',
    })
  }
  if (err instanceof ApiError) return describeApiError(err)
  if (err instanceof TimeoutError)
    return view({ title: '请求超时', message: err.message, action: 'retry' })
  if (err instanceof NetworkError)
    return view({ title: '网络异常', message: err.message, action: 'retry' })
  if (err instanceof AbortError)
    return view({ title: '请求已取消', message: err.message, action: 'none' })
  const message = err instanceof Error ? err.message : String(err)
  return view({ title: '操作失败', message, action: 'none' })
}

function describeApiError(err: ApiError): MediaErrorView {
  const code = err.code ?? null
  const [title, action] = classify(code, err.status)
  const details = isRecord(err.details) ? err.details : {}
  return view({
    code,
    status: err.status,
    title,
    message: err.message,
    action,
    traceId: err.traceId ?? null,
    fields: code === 'VALIDATION_ERROR' ? fieldErrors(details.fields) : [],
    existingId: action === 'open_existing' ? existingIdOf(details) : null,
    retryAfterSeconds:
      action === 'wait' && err.status === 429
        ? (err.retryAfterSeconds ?? retryAfterOf(details))
        : null,
  })
}

function classify(code: string | null, status: number): [string, MediaErrorAction] {
  if (code && BY_CODE[code]) return BY_CODE[code]
  if (code?.endsWith('_OUTCOME_UNKNOWN') || code === 'DELIVERY_NOT_RETRYABLE') {
    return ['结果待核实，不能重发', 'show_evidence']
  }
  if (status === 429) return ['请求太频繁', 'wait']
  if (code?.startsWith('MEDIA_')) return ['原生媒体后端不可用', 'unavailable']
  if (code?.startsWith('SEARCH_')) return ['搜索来源不可用', 'unavailable']
  return ['操作失败', 'none']
}

function fieldErrors(raw: unknown): FieldError[] {
  if (!Array.isArray(raw)) return []
  return raw.filter(isRecord).map((item) => {
    const loc = Array.isArray(item.loc) ? item.loc.map(String) : []
    const path = (loc[0] === 'body' ? loc.slice(1) : loc).join('.')
    const type = typeof item.type === 'string' ? item.type : ''
    return { path, message: FIELD_MESSAGES[type] ?? '格式不对' }
  })
}

function existingIdOf(details: Record<string, unknown>): string | null {
  for (const key of ['existing_id', 'existing_subscription_id', 'existing_job_id', 'job_id']) {
    const value = details[key]
    if (typeof value === 'string' && value) return value
  }
  return null
}

function retryAfterOf(details: Record<string, unknown>): number {
  const seconds = details.retry_after_seconds ?? details.retry_after
  if (typeof seconds === 'number' && seconds > 0) return Math.ceil(seconds)
  const at =
    typeof details.retry_at_ms === 'number'
      ? details.retry_at_ms
      : typeof details.retry_at === 'string'
        ? Date.parse(details.retry_at)
        : NaN
  if (Number.isFinite(at)) return Math.max(1, Math.ceil((at - Date.now()) / 1000))
  return DEFAULT_RETRY_AFTER_SECONDS
}

function view(
  partial: Partial<MediaErrorView> & Pick<MediaErrorView, 'title' | 'message' | 'action'>,
): MediaErrorView {
  return {
    code: null,
    status: null,
    fields: [],
    existingId: null,
    retryAfterSeconds: null,
    traceId: null,
    ...partial,
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
