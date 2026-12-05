// features/media/jobPresentation.ts —— 原生媒体任务的展示规则（设计文档 4.7）
// 只决定文案、色调和归到哪个分区，不推测后端没给的状态；没见过的状态原样显示，归到「需要处理」。
import type { DeliverySummary, JobView } from '@/types/media'

export type JobLane = 'attention' | 'running' | 'queued' | 'done'
export type Tone = 'neutral' | 'info' | 'success' | 'warning' | 'danger'

export interface JobStateView {
  label: string
  lane: JobLane
  tone: Tone
  unknown?: boolean
}

const STATES: Record<string, JobStateView> = {
  queued: { label: '排队中', lane: 'queued', tone: 'neutral' },
  waiting_retry: { label: '等待重试', lane: 'queued', tone: 'warning' },
  running: { label: '进行中', lane: 'running', tone: 'info' },
  waiting_external: { label: '等待转存', lane: 'running', tone: 'info' },
  reconciling: { label: '核实中', lane: 'running', tone: 'warning' },
  cancel_requested: { label: '取消中', lane: 'running', tone: 'warning' },
  waiting_review: { label: '待人工确认', lane: 'attention', tone: 'warning' },
  failed: { label: '失败', lane: 'attention', tone: 'danger' },
  partial_success: { label: '部分完成', lane: 'attention', tone: 'warning' },
  succeeded: { label: '完成', lane: 'done', tone: 'success' },
  cancelled: { label: '已取消', lane: 'done', tone: 'neutral' },
}

const TERMINAL = new Set(['succeeded', 'partial_success', 'failed', 'cancelled'])

/** 后端 jobs/display.py 没配中文名的任务类型，前端兜底（后端 B5 补全后这里只起备用作用） */
const KIND_LABELS: Record<string, string> = {
  'subscription.run': '订阅',
  'subscription.batch_run': '批量订阅',
  'subscription.search': '订阅搜索预览',
  'subscription.cleanup': '订阅清理',
  'telegram.command': 'TG Bot 指令',
  'strm.generate': 'STRM 生成',
  'strm.repair': 'STRM 修复',
  'strm.task': 'STRM 任务',
  'strm.convert': 'STRM 批量转换',
  'strm.cleanup_preview': 'STRM 清理预览',
  'library.scan': '网盘扫描',
  'library.analyze': '目录分析',
  'share.analyze': '分享分析',
  'share.strm': '分享 STRM 生成',
  'playback.cleanup': '分享目录清理',
  'playback.materialize': '分享播放副本',
  'playback.rotate': '播放授权轮换',
  'emby.delete': 'Emby 媒体删除',
  'plan.build': '生成整理计划',
  'plan.execute': '执行整理计划',
  'transfer.execute': '转存',
  'acquisition.offline': '云下载',
  'resource.unlock': '资源解锁',
  'directory.action': '目录操作',
  'automation.run': '自动任务',
  'maintenance.run': '维护任务',
  'bot.organization': 'Bot 整理',
  'legacy.preview': 'MediaHelp 导入预览',
  'legacy.import': 'MediaHelp 导入',
}

const UNITS: Record<string, string> = {
  files: '个文件',
  items: '项',
  bytes: '字节',
  directories: '个目录',
  subscriptions: '个订阅',
  episodes: '集',
  // 搜索步骤：向来源发的请求数、读到的结果页数（后端 search/checkpoints.py）
  requests: '个请求',
  pages: '页',
}

export function jobState(state: string): JobStateView {
  return STATES[state] ?? { label: state, lane: 'attention', tone: 'neutral', unknown: true }
}

export type StepStateView = Pick<JobStateView, 'label' | 'tone' | 'unknown'>

/** 步骤（`steps[].state`）用后端 stores/jobs.py `_STEPS` 那一套，和任务状态不同：做完是 confirmed */
const STEP_STATES: Record<string, StepStateView> = {
  pending: { label: '未开始', tone: 'neutral' },
  running: { label: '进行中', tone: 'info' },
  waiting: { label: '等待中', tone: 'info' },
  confirmed: { label: '完成', tone: 'success' },
  failed: { label: '失败', tone: 'danger' },
  skipped: { label: '已跳过', tone: 'neutral' },
  unknown: { label: '结果待核实', tone: 'warning' },
}

export function stepState(state: string): StepStateView {
  return STEP_STATES[state] ?? { label: state, tone: 'neutral', unknown: true }
}

export function isTerminal(state: string): boolean {
  return TERMINAL.has(state)
}

export function jobLane(job: Pick<JobView, 'state' | 'effects'>): JobLane {
  if (job.state === 'reconciling' && job.effects.unknown_operations > 0) return 'attention'
  return jobState(job.state).lane
}

export function kindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? kind
}

/** 前端认识的任务类型，给历史表的类型筛选用 */
export function kindOptions(): Array<{ value: string; label: string }> {
  return Object.entries(KIND_LABELS).map(([value, label]) => ({ value, label }))
}

export function jobTitle(job: Pick<JobView, 'task_name' | 'kind'>): string {
  return job.task_name && job.task_name !== job.kind ? job.task_name : kindLabel(job.kind)
}

export function jobProgressText(job: Pick<JobView, 'progress'>): string | null {
  const progress = job.progress
  if (!progress) return null
  const processed = typeof progress.processed === 'number' ? progress.processed : null
  if (processed === null) return null
  const total = typeof progress.total === 'number' ? progress.total : null
  const unit = typeof progress.unit === 'string' ? (UNITS[progress.unit] ?? progress.unit) : ''
  const suffix = unit ? ` ${unit}` : ''
  return total === null ? `已处理 ${processed}${suffix}` : `${processed} / ${total}${suffix}`
}

export type StageKey = 'accepted' | 'saved' | 'strm' | 'refresh' | 'notify'
export type StageState =
  | 'done'
  | 'active'
  | 'pending'
  | 'partial'
  | 'unknown'
  | 'failed'
  | 'skipped'
  | 'none'

export interface ResultStage {
  key: StageKey
  label: string
  state: StageState
  detail: string
}

/**
 * 受理 / 保存 / STRM / 刷新 / 通知五类结果分开显示（API 规格 §9）。
 * 通知失败不影响前四格；Emby 的 sent 只表示刷新请求已确认，不代表已经入库。
 */
export function resultStages(job: JobView): ResultStage[] {
  const phase = workPhase(job.state)
  const {
    verified_files: saved,
    committed_artifacts: strm,
    unknown_operations: unknown,
  } = job.effects
  return [
    {
      key: 'accepted',
      label: '受理',
      state: acceptedStage(job.state),
      detail: jobState(job.state).label,
    },
    {
      key: 'saved',
      label: '保存',
      ...(unknown > 0
        ? { state: 'unknown', detail: `${unknown} 项待核实` }
        : countStage(saved, phase, '个文件')),
    },
    { key: 'strm', label: 'STRM', ...countStage(strm, phase, '个') },
    { key: 'refresh', label: '刷新', ...deliveryStage(job.postprocess.emby_refresh, '已请求刷新') },
    { key: 'notify', label: '通知', ...deliveryStage(job.postprocess.notify, '已发送') },
  ]
}

/** 「受理」格写的是任务状态，颜色也跟着任务状态：失败标红、待核实和部分完成标黄，不一律标成完成 */
function acceptedStage(state: string): StageState {
  const view = jobState(state)
  if (view.tone === 'success') return 'done'
  if (view.tone === 'danger') return 'failed'
  if (view.tone === 'warning') return state === 'partial_success' ? 'partial' : 'unknown'
  if (view.tone === 'info') return 'active'
  return view.lane === 'queued' ? 'pending' : 'none'
}

/** 任务走到哪了：还在排队（含等待重试）、在跑、已结束 */
type WorkPhase = 'pending' | 'working' | 'finished'

function workPhase(state: string): WorkPhase {
  if (isTerminal(state)) return 'finished'
  return jobState(state).lane === 'queued' ? 'pending' : 'working'
}

function countStage(
  count: number,
  phase: WorkPhase,
  unit: string,
): Pick<ResultStage, 'state' | 'detail'> {
  if (count > 0) return { state: 'done', detail: `${count} ${unit}` }
  if (phase === 'finished') return { state: 'none', detail: '无' }
  return phase === 'pending'
    ? { state: 'pending', detail: '未开始' }
    : { state: 'active', detail: '进行中' }
}

function deliveryStage(
  receipts: DeliverySummary[],
  sentLabel: string,
): Pick<ResultStage, 'state' | 'detail'> {
  if (receipts.length === 0) return { state: 'none', detail: '无' }
  const states = new Set(receipts.map((r) => r.state))
  if (states.has('unknown')) return { state: 'unknown', detail: '结果待核实' }
  if (states.has('failed')) return { state: 'failed', detail: '失败' }
  if (states.has('partial_success')) return { state: 'partial', detail: '部分送达' }
  if (states.has('pending') || states.has('dispatching'))
    return { state: 'active', detail: '发送中' }
  if (states.size === 1 && states.has('skipped')) return { state: 'skipped', detail: '未实际发送' }
  return { state: 'done', detail: sentLabel }
}
