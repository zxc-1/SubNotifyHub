// features/rapid/utils.ts —— 秒传状态展示配置 + 进度/筛选辅助
// 格式化函数（formatBytes/relativeTime/formatDateTime）直接复用 dedup/utils。

import {
  ERROR_MESSAGES,
  type RapidAttemptView,
  type RapidTaskView,
  type StatusFilter,
  type TaskStatus,
} from './types'

export { formatBytes, formatNumber, relativeTime, formatDateTime } from '../dedup/utils'

// ============ 状态配置表 ============

export interface StatusMeta {
  label: string
  // tone 决定徽标配色，对应 legacy 的 chip 语义色
  tone: 'pending' | 'running' | 'waiting' | 'success' | 'failed' | 'cancelled' | 'skipped'
}

const STATUS_META: Record<string, StatusMeta> = {
  pending: { label: '等待中', tone: 'pending' },
  detecting: { label: '检测中', tone: 'running' },
  probing_native: { label: '探测原生', tone: 'running' },
  receiving: { label: '接收中', tone: 'running' },
  resolving_openlist: { label: '解析中转', tone: 'running' },
  preflighting: { label: '检查秒传', tone: 'running' },
  hashing: { label: '计算哈希', tone: 'running' },
  rapiding: { label: '检查秒传', tone: 'running' },
  uploading: { label: '上传中', tone: 'running' },
  moving: { label: 'PowerList 传输中', tone: 'running' },
  cancel_requested: { label: '取消中', tone: 'running' },
  awaiting_confirmation: { label: '等待确认', tone: 'waiting' },
  success: { label: '已入库', tone: 'success' },
  failed: { label: '失败', tone: 'failed' },
  skipped: { label: '已跳过', tone: 'skipped' },
  cancelled: { label: '已取消', tone: 'cancelled' },
  cleaning: { label: '清理中', tone: 'running' },
  cleaned: { label: '已清理', tone: 'success' },
}

export function statusMeta(status: string | null | undefined): StatusMeta {
  if (status && STATUS_META[status]) return STATUS_META[status]
  return { label: '未知状态', tone: 'pending' }
}

// ============ 终态 / 运行态判断 ============

const TERMINAL_STATES = new Set(['success', 'failed', 'skipped', 'cancelled', 'cleaned'])
const RUNNING_STATES = new Set([
  'detecting',
  'probing_native',
  'receiving',
  'resolving_openlist',
  'preflighting',
  'hashing',
  'rapiding',
  'uploading',
  'moving',
  'cancel_requested',
  'awaiting_confirmation',
  'cleaning',
])

const BYTE_PROGRESS_STATES = new Set(['hashing', 'uploading', 'moving'])

export function isTerminalTask(status: string | null | undefined): boolean {
  return !!status && TERMINAL_STATES.has(status)
}

export function isRunningTask(status: string | null | undefined): boolean {
  return !!status && (RUNNING_STATES.has(status) || status === 'pending')
}

export function isByteProgressTask(status: string | null | undefined): boolean {
  return !!status && BYTE_PROGRESS_STATES.has(status)
}

// 可重试：与后端 retry_task 规则一致（仅终态且非 success 可重试）
export function canRetry(status: string | null | undefined): boolean {
  return !!status && TERMINAL_STATES.has(status) && status !== 'success' && status !== 'cleaned'
}

// 可取消：pending 或运行中
export function canCancel(status: string | null | undefined): boolean {
  return (
    status === 'pending' ||
    (!!status && RUNNING_STATES.has(status) && status !== 'cancel_requested')
  )
}

export function canConfirm(status: string | null | undefined): boolean {
  return status === 'awaiting_confirmation'
}

export function canDeleteTask(task: RapidTaskView | null | undefined): boolean {
  return (
    !!task && task.status === 'failed' && task.batch_id === null && task.parent_task_id === null
  )
}

// ============ 进度百分比 ============

export function progressPercent(progressBytes: number, totalBytes: number): number {
  if (!totalBytes || totalBytes <= 0) return 0
  return Math.max(0, Math.min(100, Math.round((progressBytes / totalBytes) * 100)))
}

// ============ 分区：进行中 / 需要处理 / 最近完成 ============
// 每个状态只归一个区。「全部」三区各按自己的状态向后端取数、各自翻页：
// 单列表按创建时间截一页时，排在后面的进行中 / 失败任务会被挤出页面（status 支持逗号多值，cursor 在筛选前定位）。

export type SectionKey = 'active' | 'attention' | 'done'

const ATTENTION_STATUSES = ['awaiting_confirmation', 'failed'] as const
const DONE_STATUSES = ['success', 'skipped', 'cancelled', 'cleaned'] as const
const ACTIVE_STATUSES = ['pending', ...[...RUNNING_STATES].filter((s) => s !== 'awaiting_confirmation')]

export function sectionOf(status: string | null | undefined): SectionKey {
  const s = String(status || '')
  if ((ATTENTION_STATUSES as readonly string[]).includes(s)) return 'attention'
  if (s === 'pending' || RUNNING_STATES.has(s)) return 'active'
  return 'done'
}

export interface SectionQuery {
  key: SectionKey
  statuses: readonly string[]
  pageSize: number
}

// 进行中一页 50 条（与后端 SSE 拉取的条数一致）；卡片区和海报网格按整行取
const PAGE_SIZE: Record<SectionKey, number> = { active: 50, attention: 20, done: 24 }
const SECTION_STATUSES: Record<SectionKey, readonly string[]> = {
  active: ACTIVE_STATUSES,
  attention: ATTENTION_STATUSES,
  done: DONE_STATUSES,
}

export function sectionQueries(filter: StatusFilter): SectionQuery[] {
  const q = (key: SectionKey, statuses: readonly string[] = SECTION_STATUSES[key]): SectionQuery => ({
    key,
    statuses,
    pageSize: PAGE_SIZE[key],
  })
  if (filter === 'running') return [q('active')]
  if (filter === 'waiting') return [q('attention', ['awaiting_confirmation'])]
  if (filter === 'failed') return [q('attention', ['failed'])]
  if (filter === 'success') return [q('done', ['success', 'cleaned'])]
  return [q('active'), q('attention'), q('done')]
}

export interface RapidTabCounts {
  all: number
  running: number
  waiting: number
  failed: number
  success: number
}

// tab 计数按后端全量 status_counts 汇总（不随当前筛选变化），口径与 sectionQueries 一致；
// 进行中与待确认互斥：待确认是需要用户动手的状态，不算「正在跑」。
export function tabCountsFrom(statusCounts: Record<string, number>): RapidTabCounts {
  const out: RapidTabCounts = { all: 0, running: 0, waiting: 0, failed: 0, success: 0 }
  for (const [status, n] of Object.entries(statusCounts)) {
    out.all += n
    if (sectionOf(status) === 'active') out.running += n
    if (status === 'awaiting_confirmation') out.waiting += n
    if (status === 'failed') out.failed += n
    if (status === 'success' || status === 'cleaned') out.success += n
  }
  return out
}

export function matchesFilter(status: string, filter: StatusFilter): boolean {
  return sectionQueries(filter).some((q) => q.statuses.includes(status))
}

// ============ source_type 中文 ============

const SOURCE_LABELS: Record<string, string> = {
  share_url: '分享链接',
  provider_share_entry: '分享文件',
  provider_share_directory: '分享目录',
  openlist_path: 'PowerList 路径',
  openlist_share: 'PowerList 分享',
  dynamic_share: '动态分享',
}

// 任务展示用文件名：取 source_path/source_identity 的 basename，兜底 task_id。
// 卡片主标题、详情抽屉标题、媒体信息解析请求共用同一来源。
export function taskFileName(task: RapidTaskView): string {
  const p = task.source_path || task.source_identity || ''
  const parts = p.split('/').filter(Boolean)
  return parts.length ? parts[parts.length - 1] : p || task.task_id
}

export function sourceLabel(t: string | null | undefined): string {
  return (t && SOURCE_LABELS[t]) || t || '—'
}

export function targetLabel(t: string | null | undefined): string {
  if (t === '115_normal') return '115 普通'
  if (t === '115_open') return '115 开放'
  return t || '—'
}

const PROVIDER_LABELS: Record<string, string> = {
  quark: '夸克',
  uc: 'UC',
  baidu: '百度',
  pan123: '123云盘',
  cloud189: '天翼云盘',
  thunder: '迅雷',
  pikpak: 'PikPak',
  aliyun: '阿里云盘',
  guangya: '光鸭网盘',
  quark_share: '夸克',
  uc_share: 'UC',
  baidu_share: '百度',
  '123_share': '123云盘',
  '189_share': '天翼云盘',
  thunder_share: '迅雷',
  pikpak_share: 'PikPak',
  aliyun_share: '阿里云盘',
  guangya_share: '光鸭网盘',
}

export function providerLabel(value: string | null | undefined): string {
  const key = String(value || '').trim()
  return PROVIDER_LABELS[key] || key || '—'
}

// ============ 内部模式 / 尝试阶段中文 ============

const TRANSFER_MODE_LABELS: Record<string, string> = {
  target_hash_rapid: '115 秒传',
  target_native_upload: '普通上传',
  same_provider_receive: '同平台转存',
  metadata_bridge: '读取文件信息',
  hybrid_hash_then_rapid: '计算哈希后秒传',
  rapid_then_upload: '历史版本真实上传',
  openlist_copy: 'PowerList 传输',
  openlist_move: 'PowerList 传输',
  direct_link_only: '仅取得直链',
  reject: '未完成传输',
}

const MATERIAL_MODE_LABELS: Record<string, string> = {
  strict_rapid: '使用来源哈希',
  hybrid_hash_then_rapid: '读取原内容并计算哈希',
  reject: '未获得秒传素材',
}

const SOURCE_STAGE_LABELS: Record<string, string> = {
  native: '来源平台',
  openlist: 'PowerList',
  hybrid: '读取源文件',
  none: '未确定',
}

const ATTEMPT_PHASE_LABELS: Record<string, string> = {
  submit: '已提交任务',
  resume: '服务重启后恢复任务',
  resume_cancelled: '服务重启后完成取消',
  resume_failed: '服务重启后恢复失败',
  retry: '重新发起任务',
  retry_batch: '批量重新发起任务',
  native_probe: '检查来源平台能力',
  same_provider_receive: '尝试同平台转存',
  source_metadata_bridge: '已读取源文件信息',
  preflight_range: '检查源文件下载链路',
  await_confirmation: '等待用户确认',
  target_rapid_init: '尝试 115 秒传',
  target_sign_check: '完成 115 秒传校验',
  target_native_upload: '普通上传到 115',
  target_verify: '校验 115 交付结果',
  source_hash: '读取原内容并计算哈希',
  openlist_transfer: 'PowerList 传输',
  direct_link_only: '已取得源文件直链，但未创建目标文件',
  upload_fallback: '历史版本真实上传',
  confirm: '用户已确认继续',
  cancel: '用户取消任务',
  cancel_batch: '取消批量任务',
  cleanup: '清理临时资源',
}

export function transferModeLabel(value: string | null | undefined): string {
  if (!value) return '尚未确定'
  return TRANSFER_MODE_LABELS[value] || '其他传输方式'
}

export function materialModeLabel(value: string | null | undefined): string {
  if (!value) return '尚未确定'
  return MATERIAL_MODE_LABELS[value] || '其他素材方式'
}

export function sourceStageLabel(value: string | null | undefined): string {
  if (!value) return '尚未确定'
  return SOURCE_STAGE_LABELS[value] || '其他来源阶段'
}

export function attemptPhaseLabel(value: string | null | undefined): string {
  if (!value) return '处理任务'
  return ATTEMPT_PHASE_LABELS[value] || '其他处理步骤'
}

function isOpenListSourceMissing(
  code: string | null | undefined,
  message?: string | null,
): boolean {
  return code === 'OPENLIST_API_FAILED' && /\bobject not found\b/i.test(String(message || ''))
}

export function userFacingError(code: string | null | undefined, message?: string | null): string {
  if (isOpenListSourceMissing(code, message)) return 'PowerList 中已找不到源文件'
  if (code && ERROR_MESSAGES[code]) return ERROR_MESSAGES[code]
  const fallback = String(message || '').trim()
  if (fallback && /[\u3400-\u9fff]/.test(fallback)) return fallback
  return '任务处理失败，请重试或检查相关配置'
}

export interface RapidKeyProgressItem {
  key: string
  label: string
  tone: 'default' | 'waiting' | 'error'
}

const HIDDEN_ATTEMPT_PHASES = new Set([
  'submit',
  'resume',
  'resume_cancelled',
  'resume_failed',
  'retry',
  'retry_batch',
  'direct_link_only',
])

export function keyProgressItems(
  attempts: RapidAttemptView[],
  task: RapidTaskView,
): RapidKeyProgressItem[] {
  if (
    task.transfer_mode === 'openlist_copy' ||
    task.transfer_mode === 'openlist_move' ||
    task.status === 'moving'
  ) {
    return []
  }
  const items: RapidKeyProgressItem[] = []

  const upsert = (item: RapidKeyProgressItem): void => {
    const index = items.findIndex((existing) => existing.key === item.key)
    if (index >= 0) items[index] = item
    else items.push(item)
  }
  const addError = (code: string | null, message: string | null): void => {
    const label = userFacingError(code, message)
    upsert({ key: `error:${label}`, label, tone: 'error' })
  }

  for (const attempt of attempts) {
    const phase = attempt.phase || ''
    if (HIDDEN_ATTEMPT_PHASES.has(phase)) continue

    if (['native_probe', 'source_metadata_bridge', 'preflight_range'].includes(phase)) {
      if (attempt.error_code) addError(attempt.error_code, attempt.error_message)
      else upsert({ key: 'source-ready', label: '源文件已就绪', tone: 'default' })
      continue
    }
    if (phase === 'same_provider_receive') {
      if (attempt.error_code) addError(attempt.error_code, attempt.error_message)
      else upsert({ key: 'same-provider', label: '已尝试同平台转存', tone: 'default' })
      continue
    }
    if (phase === 'target_rapid_init' || phase === 'target_sign_check') {
      if (attempt.error_code === 'TARGET_RAPID_MISS') {
        upsert({ key: 'target-rapid', label: '115 秒传未命中', tone: 'waiting' })
      } else if (attempt.error_code) {
        addError(attempt.error_code, attempt.error_message)
      } else {
        upsert({ key: 'target-rapid', label: '已尝试 115 秒传', tone: 'default' })
      }
      continue
    }
    if (phase === 'target_verify') {
      if (attempt.error_code) addError(attempt.error_code, attempt.error_message)
      else
        upsert({
          key: 'target-verified',
          label:
            attempt.transfer_mode === 'target_hash_rapid'
              ? '115 秒传已完成并校验'
              : '普通上传已完成并校验',
          tone: 'default',
        })
      continue
    }
    if (phase === 'await_confirmation') {
      upsert({
        key: 'confirmation',
        label: '等待继续入库',
        tone: 'waiting',
      })
      continue
    }
    if (phase === 'confirm') {
      upsert({
        key: 'confirmation',
        label: '已确认继续入库',
        tone: 'default',
      })
      continue
    }
    if (phase === 'upload_fallback') {
      if (attempt.error_code) addError(attempt.error_code, attempt.error_message)
      else {
        upsert({
          key: 'upload',
          label: task.status === 'success' ? '历史版本上传已完成' : '历史版本正在上传',
          tone: 'default',
        })
      }
      continue
    }
    if (phase === 'cancel' || phase === 'cancel_batch') {
      upsert({ key: 'cancel', label: '任务已取消', tone: 'default' })
      continue
    }
    if (phase === 'cleanup') {
      if (attempt.error_code) addError(attempt.error_code, attempt.error_message)
      continue
    }
    if (attempt.error_code) addError(attempt.error_code, attempt.error_message)
  }

  return items.slice(-4)
}

// ============ 当前结果 / 下一步 ============

export interface TaskSummary {
  result: string
  detail: string
  next: string | null
  tone: StatusMeta['tone']
}

const RUNNING_DETAILS: Record<string, string> = {
  pending: '任务已进入处理队列。',
  detecting: '正在识别来源平台。',
  probing_native: '正在检查来源平台可用能力。',
  receiving: '正在执行同平台转存。',
  resolving_openlist: '正在解析源文件和下载链接。',
  preflighting: '正在检查是否可以秒传到 115。',
  hashing: '正在读取原文件内容并计算 115 秒传所需哈希。',
  rapiding: '正在检查是否可以秒传到 115。',
  uploading: '正在把原文件上传到 115。',
  moving: '正在通过 PowerList 入库 115。',
  cancel_requested: '正在停止任务并清理执行状态。',
  cleaning: '正在清理临时资源。',
}

export function taskSummary(task: RapidTaskView): TaskSummary {
  const status = String(task.status || '')
  if (status === 'awaiting_confirmation') {
    return {
      result: '历史任务等待继续入库',
      detail: '继续后将先尝试 115 秒传；未命中则通过 PowerList 传输。',
      next: '继续入库，或取消任务',
      tone: 'waiting',
    }
  }
  const isOpenListTransferTask =
    task.transfer_mode === 'openlist_copy' ||
    task.transfer_mode === 'openlist_move' ||
    status === 'moving'
  if (isOpenListTransferTask && status === 'moving') {
    return {
      result: 'PowerList 传输中',
      detail: RUNNING_DETAILS.moving,
      next: null,
      tone: 'running',
    }
  }
  if (isOpenListTransferTask && (status === 'success' || status === 'cleaned')) {
    return {
      result: '已入库',
      detail: '文件已入库 115。',
      next: null,
      tone: 'success',
    }
  }
  if (status === 'failed') {
    if (isOpenListSourceMissing(task.error_code, task.error_message)) {
      return {
        result: 'PowerList 中已找不到源文件',
        detail: '该任务引用的源路径已经失效，原任务无法继续上传。',
        next: '请从原分享重新选择文件并提交',
        tone: 'failed',
      }
    }
    return {
      result: userFacingError(task.error_code, task.error_message),
      detail: '任务未完成，目标网盘中没有创建可用文件。',
      next: '可重试任务，或检查相关配置',
      tone: 'failed',
    }
  }
  if (status === 'success' || status === 'cleaned') {
    return {
      result: '已入库',
      detail: '文件已入库 115。',
      next: null,
      tone: 'success',
    }
  }
  if (status === 'cancelled') {
    return {
      result: '任务已取消',
      detail: '任务不会继续传输。',
      next: null,
      tone: 'cancelled',
    }
  }
  if (status === 'skipped') {
    return {
      result: '任务已跳过',
      detail: '当前文件未执行传输。',
      next: '可根据需要重新发起任务',
      tone: 'skipped',
    }
  }
  const meta = statusMeta(status)
  return {
    result: meta.label,
    detail: RUNNING_DETAILS[status] || '任务正在处理中。',
    next: '无需操作，完成后会自动更新',
    tone: meta.tone,
  }
}

// ============ 错误码翻译（从 types.ts 导出） ============

export { translateError } from './types'

export type { TaskStatus }
