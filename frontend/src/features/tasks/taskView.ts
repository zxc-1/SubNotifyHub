// features/tasks/taskView.ts —— 任务中心卡片、调度条和详情里的文案规则
// 只按后端给的字段和 actions 决定显示什么，不猜后端没给的状态。
import { jobState, jobTitle, type Tone } from '@/features/media/jobPresentation'
import { progressPercent, providerLabel, statusMeta, type StatusMeta } from '@/features/rapid/utils'
import { formatBytes, formatDateTime } from '@/utils/format'
import type { HealthView, JobView, TaskCenterDedupTask, TaskCenterRapidTask } from '@/types/media'

export type CardAction = 'resume' | 'retry' | 'cancel' | 'inspect'

export interface ActionView {
  action: CardAction
  label: string
}

type AttentionJob = Pick<JobView, 'state' | 'actions' | 'effects' | 'error'>

/** 「需要处理」每张卡只给一个推荐动作（设计 6.1）；能不能做全看后端的 actions */
export function attentionAction(job: Omit<AttentionJob, 'error'>): ActionView {
  if (job.state === 'waiting_review' && job.actions.resume)
    return { action: 'resume', label: '确认后继续' }
  if ((job.state === 'failed' || job.state === 'partial_success') && job.actions.retry)
    return { action: 'retry', label: '重试' }
  if (job.effects.unknown_operations > 0) return { action: 'inspect', label: '查看待核实项' }
  return { action: 'inspect', label: '查看详情' }
}

/** 一句话说明为什么出现在「需要处理」 */
export function attentionReason(job: AttentionJob): string {
  const unknown = job.effects.unknown_operations
  if (unknown > 0) {
    return job.state === 'waiting_review'
      ? `有 ${unknown} 项结果待核实，核实前不能继续`
      : `有 ${unknown} 项结果待核实`
  }
  if (job.state === 'waiting_review') return '等你确认后继续'
  if (job.state === 'partial_success') {
    return job.actions.retry ? '部分完成，可以重试没完成的部分' : '部分完成'
  }
  return errorText(job.error) ?? jobState(job.state).label
}

/** 任务的 error 是 {code, message}；后端没写说明时 message 就是错误码，只显示一次 */
export function errorText(error: JobView['error']): string | null {
  if (!error) return null
  const code = typeof error.code === 'string' && error.code ? error.code : null
  const message =
    typeof error.message === 'string' && error.message && error.message !== code
      ? error.message
      : null
  if (message && code) return `${message}（${code}）`
  return message ?? code
}

export interface Fact {
  key: string
  label: string
  value: string
  tone: Tone
  /** 值是相对时间时，悬停显示的绝对时间 */
  title?: string
}

/**
 * 调度条（/health）。执行中写成「正在跑的任务 / 同时执行数」，同时执行数取 health.worker.capacity：
 * 后端正在用的上限（保存任务设置时立刻生效），和正在跑的个数出自同一次响应；不是正整数时只写
 * 正在跑的个数。不用 health.worker.active：那是 worker 循环数，比同时执行数多一个（专门留给取消、
 * 核实），设成 1 时会写成「1 / 2」。过期租约、待核实大于 0 时标警告色。
 */
export function schedulerFacts(health: HealthView, now: number = Date.now()): Fact[] {
  const counts = health.job_counts
  const running = counts.running ?? 0
  const capacity = health.worker?.capacity
  const limit = Number.isInteger(capacity) && capacity > 0 ? capacity : null
  const queued = (counts.queued ?? 0) + (counts.waiting_retry ?? 0)
  const oldest = Date.parse(health.oldest_queued_at ?? '')
  const tick = Date.parse(health.scheduler_last_tick_at ?? '')
  const warnIf = (n: number): Tone => (n > 0 ? 'warning' : 'neutral')
  return [
    {
      key: 'running',
      label: '执行中',
      value: limit === null ? String(running) : `${running} / ${limit}`,
      tone: running > 0 ? 'info' : 'neutral',
    },
    { key: 'queued', label: '排队', value: String(queued), tone: 'neutral' },
    {
      key: 'oldest',
      label: '最早排队',
      value: Number.isFinite(oldest) ? ago(oldest, now) : '无',
      tone: 'neutral',
      ...(Number.isFinite(oldest) ? { title: formatDateTime(oldest) } : {}),
    },
    {
      key: 'stale',
      label: '过期租约',
      value: String(health.stale_lease_count),
      tone: warnIf(health.stale_lease_count),
    },
    {
      key: 'unknown',
      label: '待核实',
      value: String(health.pending_unknown_count),
      tone: warnIf(health.pending_unknown_count),
    },
    {
      key: 'scheduler',
      label: '定时',
      value: health.scheduler_paused
        ? '已暂停'
        : Number.isFinite(tick)
          ? `${ago(tick, now)}运行过`
          : '还没运行',
      tone: health.scheduler_paused ? 'warning' : 'neutral',
      ...(Number.isFinite(tick) ? { title: formatDateTime(tick) } : {}),
    },
  ]
}

/** 和 utils/format 的 formatRelativeTime 同一套说法，但「现在」由调用方给，便于测试和统一时钟 */
export function ago(ts: number, now: number): string {
  const min = Math.floor((now - ts) / 60_000)
  if (min < 1) return '刚刚'
  if (min < 60) return `${min} 分钟前`
  const hr = Math.floor(min / 60)
  if (hr < 24) return `${hr} 小时前`
  const day = Math.floor(hr / 24)
  if (day < 30) return `${day} 天前`
  return new Date(ts).toLocaleDateString('zh-CN')
}

/** 延后任务离可以执行还有多久 */
export function until(ts: number, now: number): string {
  const min = Math.floor((ts - now) / 60_000)
  if (min < 1) return '马上'
  if (min < 60) return `${min} 分钟后`
  const hr = Math.floor(min / 60)
  if (hr < 24) return `${hr} 小时后`
  return `${Math.floor(hr / 24)} 天后`
}

export function durationText(ms: number): string {
  const sec = Math.max(0, Math.round(ms / 1000))
  if (sec < 60) return `${sec} 秒`
  const min = Math.floor(sec / 60)
  if (min < 60) return sec % 60 ? `${min} 分 ${sec % 60} 秒` : `${min} 分`
  const hr = Math.floor(min / 60)
  return min % 60 ? `${hr} 小时 ${min % 60} 分` : `${hr} 小时`
}

/**
 * 取消前的确认框。媒体任务写明已保存的文件不会删（API 规格：取消不会自动删掉已保存的文件；
 * 在跑的任务发取消请求后先核实再停）；秒传沿用秒传页详情里的确认文案；去重扫描停下后可以再扫。
 * 确认框的取消按钮写「不取消」，免得和「取消任务」两个「取消」分不清。
 */
export function cancelConfirm(target: JobView | TaskCenterRapidTask | TaskCenterDedupTask): {
  title: string
  message: string
  okText: string
  cancelText: string
  danger: boolean
} {
  if (!('engine' in target)) {
    return {
      title: `取消「${jobTitle(target)}」？`,
      message: '已经保存到网盘的文件不会删掉。在跑的任务会先核实已经发出的操作，再停下来。',
      okText: '取消任务',
      cancelText: '不取消',
      danger: true,
    }
  }
  if (target.engine === 'rapid') {
    return {
      title: `取消「${rapidCard(target).title}」？`,
      message: '已在传输中的任务会尽力中止。',
      okText: '取消任务',
      cancelText: '不取消',
      danger: true,
    }
  }
  return {
    title: '停止重复检测扫描？',
    message: '扫描会停下来，之后可以在重复清理页重新扫描。',
    okText: '停止扫描',
    cancelText: '继续扫描',
    danger: true,
  }
}

/** 耗时分两种：执行（实际占用执行槽，算超时用）和总计（从创建算起，含排队等待） */
export function durationsText(activeMs: number, wallMs: number): string {
  const active = durationText(activeMs)
  const wall = durationText(wallMs)
  return active === wall ? `执行 ${active}` : `执行 ${active} · 总计 ${wall}`
}

/** 优先级 0～100（后端 Priority 模型）；当前值不在预设里时补一项「自定义」 */
const PRIORITY_PRESETS = [
  { value: 100, label: '最高' },
  { value: 80, label: '高' },
  { value: 50, label: '普通' },
  { value: 20, label: '低' },
  { value: 0, label: '最低' },
]

export function priorityOptions(current: number): Array<{ value: number; label: string }> {
  return PRIORITY_PRESETS.some((p) => p.value === current)
    ? PRIORITY_PRESETS
    : [...PRIORITY_PRESETS, { value: current, label: `自定义 ${current}` }]
}

/** 任务来源只有这几个（后端 sql/001_core.sql 里 mw_jobs.origin 的 CHECK）；TG 是 tg，不是 telegram */
const ORIGINS: Record<string, string> = {
  admin_api: '后台',
  tg: 'TG Bot',
  forward: 'Forward',
  rex: 'Rex',
  hotlist: '热榜',
  scheduler: '定时',
  import: '导入',
  system: '系统',
}

export function originLabel(origin: string): string {
  return ORIGINS[origin] ?? origin
}

/** 历史表来源筛选的选项，和后端的取值一一对应 */
export function originOptions(): string[] {
  return Object.keys(ORIGINS)
}

const DELIVERY_STATES: Record<string, string> = {
  pending: '等待发送',
  dispatching: '发送中',
  sent: '已发送',
  partial_success: '部分送达',
  unknown: '结果未知',
  failed: '失败',
  skipped: '未实际发送',
  // 只出现在分项（各通知渠道）和计数里，整条投递按它算成失败或部分送达
  rejected_before_send: '发送前被拒',
}

/** Emby 刷新的 sent 只表示刷新请求被确认，不代表已经入库（API 规格 §9） */
export function deliveryStateLabel(state: string, kind: string): string {
  if (state === 'sent' && kind === 'emby.refresh') return '已请求刷新'
  return DELIVERY_STATES[state] ?? state
}

/** 操作回执（operation.updated 事件）的状态：已准备 → 已发出 → 已确认 / 结果待核实 / 被拒绝 */
const OPERATION_STATES: Record<string, string> = {
  prepared: '已准备',
  dispatched: '已发出',
  confirmed: '已确认',
  unknown: '结果待核实',
  rejected: '被拒绝',
}

export function operationStateLabel(state: string): string {
  return OPERATION_STATES[state] ?? state
}

export function deliveryKindLabel(kind: string): string {
  if (kind === 'emby.refresh') return 'Emby 刷新'
  if (kind === 'notify') return '通知'
  return kind
}

export interface ExternalCard {
  title: string
  stateLabel: string
  /** 状态标签的色调，和媒体任务卡同一套 */
  tone: Tone
  /** 0～100；不知道总量时为 null */
  percent: number | null
  progressText: string | null
}

const RAPID_TONES: Record<StatusMeta['tone'], Tone> = {
  running: 'info',
  pending: 'neutral',
  waiting: 'warning',
  success: 'success',
  failed: 'danger',
  cancelled: 'neutral',
  skipped: 'neutral',
}

/** 标题优先用后端给的显示名（文件名或分享标题）；没有时写来源网盘，详情去秒传页看 */
export function rapidCard(task: TaskCenterRapidTask): ExternalCard {
  const known = task.total_bytes > 0
  const meta = statusMeta(task.native_state)
  const name = task.display_name?.trim()
  return {
    title: name || `${providerLabel(task.provider)}转存`,
    stateLabel: meta.label,
    tone: RAPID_TONES[meta.tone],
    percent: known ? progressPercent(task.progress_bytes, task.total_bytes) : null,
    progressText: known
      ? `${formatBytes(task.progress_bytes)} / ${formatBytes(task.total_bytes)}`
      : null,
  }
}

const DEDUP_STATES: Record<string, { label: string; tone: Tone }> = {
  pending: { label: '等待中', tone: 'neutral' },
  running: { label: '扫描中', tone: 'info' },
  paused: { label: '已暂停', tone: 'warning' },
  completed: { label: '已完成', tone: 'success' },
  failed: { label: '失败', tone: 'danger' },
  cancelled: { label: '已取消', tone: 'neutral' },
}

/** 去重扫描的 progress 是 0～100 */
export function dedupCard(task: TaskCenterDedupTask): ExternalCard {
  const total = task.total_count
  const state = DEDUP_STATES[task.native_state] ?? { label: task.native_state, tone: 'neutral' }
  return {
    title: '重复检测扫描',
    stateLabel: state.label,
    tone: state.tone,
    percent: Number.isFinite(task.progress)
      ? Math.max(0, Math.min(100, Math.round(task.progress)))
      : null,
    progressText:
      total > 0 ? `${task.scanned_count} / ${total} 个文件` : `已扫描 ${task.scanned_count} 个文件`,
  }
}
