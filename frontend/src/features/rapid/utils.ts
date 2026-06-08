// features/rapid/utils.ts —— 秒传状态展示配置 + 进度/筛选辅助
// 格式化函数（formatBytes/relativeTime/formatDateTime）直接复用 dedup/utils。

import type { StatusFilter, TaskStatus } from './types'

export { formatBytes, formatNumber, relativeTime, formatDateTime } from '../dedup/utils'

// ============ 状态配置表 ============

export interface StatusMeta {
  label: string
  // tone 决定徽标配色，对应 legacy 的 chip 语义色
  tone: 'pending' | 'running' | 'success' | 'failed' | 'cancelled' | 'skipped'
}

const STATUS_META: Record<string, StatusMeta> = {
  pending: { label: '等待中', tone: 'pending' },
  detecting: { label: '检测中', tone: 'running' },
  probing_native: { label: '探测原生', tone: 'running' },
  receiving: { label: '接收中', tone: 'running' },
  resolving_openlist: { label: '解析中转', tone: 'running' },
  preflighting: { label: '预检中', tone: 'running' },
  hashing: { label: '计算哈希', tone: 'running' },
  rapiding: { label: '秒传中', tone: 'running' },
  uploading: { label: '上传中', tone: 'running' },
  cancel_requested: { label: '取消中', tone: 'running' },
  success: { label: '成功', tone: 'success' },
  failed: { label: '失败', tone: 'failed' },
  skipped: { label: '已跳过', tone: 'skipped' },
  cancelled: { label: '已取消', tone: 'cancelled' },
  cleaning: { label: '清理中', tone: 'running' },
  cleaned: { label: '已清理', tone: 'success' },
}

export function statusMeta(status: string | null | undefined): StatusMeta {
  if (status && STATUS_META[status]) return STATUS_META[status]
  return { label: status || '未知', tone: 'pending' }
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
  'cancel_requested',
  'cleaning',
])

export function isTerminalTask(status: string | null | undefined): boolean {
  return !!status && TERMINAL_STATES.has(status)
}

export function isRunningTask(status: string | null | undefined): boolean {
  return !!status && (RUNNING_STATES.has(status) || status === 'pending')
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

// ============ 进度百分比 ============

export function progressPercent(progressBytes: number, totalBytes: number): number {
  if (!totalBytes || totalBytes <= 0) return 0
  return Math.max(0, Math.min(100, Math.round((progressBytes / totalBytes) * 100)))
}

// ============ 状态筛选 → 后端 status query ============
// 后端 status 是单值精确匹配；“running”是聚合多态，故 running 走前端过滤、不传后端。

export function filterToQuery(filter: StatusFilter): string | null {
  if (filter === 'failed') return 'failed'
  if (filter === 'success') return 'success'
  return null // all / running 拉全量后前端过滤
}

export function matchesFilter(status: string, filter: StatusFilter): boolean {
  if (filter === 'all') return true
  if (filter === 'failed') return status === 'failed'
  if (filter === 'success') return status === 'success' || status === 'cleaned'
  if (filter === 'running') return isRunningTask(status)
  return true
}

// ============ source_type 中文 ============

const SOURCE_LABELS: Record<string, string> = {
  share_url: '分享链接',
  openlist_path: 'OpenList 路径',
  openlist_share: 'OpenList 分享',
  dynamic_share: '动态分享',
}

export function sourceLabel(t: string | null | undefined): string {
  return (t && SOURCE_LABELS[t]) || t || '—'
}

export function targetLabel(t: string | null | undefined): string {
  if (t === '115_normal') return '115 普通'
  if (t === '115_open') return '115 开放'
  return t || '—'
}

// ============ 错误码翻译（从 types.ts 导出） ============

export { translateError } from './types'

export type { TaskStatus }
