// features/subscriptions/subscriptionView.ts —— 订阅卡片、季集矩阵、自选来源、搜索预览的文案规则
// 取值都按后端代码里的真实取值写（application/usecases/media_workflows/subscriptions.py、
// subscription_finalize.py、services/media_workflows/subscriptions/selection.py 等），没见过的值原样显示。
import { codeTitle } from '@/api/media/errors'
import {
  isTerminal,
  jobState,
  type JobStateView,
  type Tone,
} from '@/features/media/jobPresentation'
import { ago, until } from '@/features/tasks/taskView'
import type {
  BatchEditResult,
  BatchRunItem,
  ManualSourceView,
  SearchCandidate,
  SubscriptionItemView,
  SubscriptionView,
} from '@/types/media'

export interface Labeled {
  label: string
  tone: Tone
}

export function subscriptionTitle(sub: Pick<SubscriptionView, 'display_name' | 'title'>): string {
  return sub.display_name?.trim() || sub.title
}

/** 卡片上的状态。自动暂停的完结剧（pause_when_complete）写已完成，比「已暂停」更有用 */
export function subscriptionStatus(
  sub: Pick<SubscriptionView, 'lifecycle' | 'completion'>,
): Labeled {
  if (sub.lifecycle === 'archived') return { label: '已归档', tone: 'neutral' }
  if (sub.completion === 'complete') return { label: '已完成', tone: 'success' }
  if (sub.lifecycle === 'paused') return { label: '已暂停', tone: 'warning' }
  return { label: '启用中', tone: 'info' }
}

export interface ProgressView {
  verified: number
  /** 想要的集数；后端不知道总集数时是 null */
  wanted: number | null
  strm: number
  unknown: number
  /** 0～1；总集数未知时为 null，不画假的百分比 */
  ratio: number | null
  text: string
}

export function progressView(sub: Pick<SubscriptionView, 'progress' | 'media_type'>): ProgressView {
  const count = (key: string) => {
    const value = sub.progress[key]
    return typeof value === 'number' ? value : 0
  }
  const verified = count('verified')
  const wanted = typeof sub.progress.wanted === 'number' ? sub.progress.wanted : null
  const base = { verified, wanted, strm: count('strm_committed'), unknown: count('unknown') }
  const ratio = wanted && wanted > 0 ? Math.min(1, verified / wanted) : wanted === 0 ? 1 : null
  if (sub.media_type === 'movie') {
    return { ...base, ratio, text: verified > 0 ? '已保存' : '还没保存' }
  }
  const text = wanted === null ? `已保存 ${verified} 集 · 总集数未知` : `${verified} / ${wanted} 集`
  return { ...base, ratio, text }
}

/** 上次结果：订阅运行的 outcome（subscription_finalize.py 等），没有时后端给的是最近一次的错误码 */
const OUTCOMES: Record<string, string> = {
  complete: '已追齐',
  updated: '有更新',
  no_update: '没有更新',
  search_incomplete: '搜索不完整',
  organization_review_required: '整理待确认',
  strm_analysis_review_required: 'STRM 待确认',
  unlock_unknown: '解锁结果待核实',
  already_verified: '已经有了',
  success: '成功',
  cancelled: '已取消',
  failed: '失败',
}

export function outcomeLabel(outcome: string | null | undefined): string | null {
  if (!outcome) return null
  return OUTCOMES[outcome] ?? codeTitle(outcome) ?? outcome
}

/** 订阅是从哪建的（created_origin，取值同任务来源：sql/001_core.sql 的 CHECK） */
const ORIGIN_BADGES: Record<string, string> = {
  admin_api: '手动',
  tg: 'TG',
  forward: 'Forward',
  rex: 'Rex',
  hotlist: '来自榜单',
  import: '导入',
  scheduler: '定时',
  system: '系统',
}

export function originBadge(origin: string): string {
  return ORIGIN_BADGES[origin] ?? origin
}

/**
 * 下次运行。暂停、归档的订阅后端不排定时（next_run_at 为空）；定时全局暂停时也为空，
 * 那时写「还没排上」（这里拿不到全局暂停的状态）。
 */
export function nextRunText(
  sub: Pick<SubscriptionView, 'schedule' | 'next_run_at' | 'lifecycle'>,
  now: number,
): string {
  if (sub.lifecycle === 'archived') return '已归档，不再运行'
  if (sub.lifecycle === 'paused') return '暂停中，不定时运行'
  if (sub.schedule.enabled !== true) return '定时未开启'
  const next = Date.parse(sub.next_run_at ?? '')
  return Number.isFinite(next) ? until(next, now) : '还没排上'
}

/** 卡片上的当前任务（最新一轮 subscription.run）：还没结束才显示，待人工确认也算 */
export function liveRun(sub: Pick<SubscriptionView, 'latest_job_state'>): JobStateView | null {
  const state = sub.latest_job_state
  if (!state || isTerminal(state)) return null
  return jobState(state)
}

/** 上次运行：结果和多久以前，都没有时为 null */
export function lastRunText(
  sub: Pick<SubscriptionView, 'last_outcome' | 'last_run_at'>,
  now: number,
): string | null {
  const outcome = outcomeLabel(sub.last_outcome)
  const at = Date.parse(sub.last_run_at ?? '')
  const parts = [outcome, Number.isFinite(at) ? ago(at, now) : null].filter(Boolean)
  return parts.length > 0 ? parts.join(' · ') : null
}

/** 没有海报（或海报加载失败）时的底色：按 TMDB ID 取色相（黄金角），同一部每次一样 */
export function posterHue(tmdbId: number): number {
  return Math.round(Math.abs(tmdbId) * 137.508) % 360
}

/**
 * 后端给的海报、背景图地址（#351）：本机海报缓存 `/poster_cache/…` 或 TMDB 原图。
 * 只认站内路径（不认 `//` 开头的跨站写法）和 http(s)，其余当没有。
 */
export function artworkUrl(value: string | null | undefined): string | null {
  if (typeof value !== 'string') return null
  if (value.startsWith('/') && !value.startsWith('//')) return value
  return /^https?:\/\//i.test(value) ? value : null
}

export interface BatchFailure {
  subscription_id: string
  title: string
  reason: string
}

/** 批量暂停、恢复、归档的逐项结果：数成功的，失败的逐个写名称和原因 */
export function batchEditSummary(
  items: BatchEditResult['items'],
  titleOf: (id: string) => string | null,
): { updated: number; failed: BatchFailure[] } {
  let updated = 0
  const failed: BatchFailure[] = []
  for (const item of items) {
    if (item.status === 'updated') updated += 1
    else {
      failed.push({
        subscription_id: item.subscription_id,
        title: titleOf(item.subscription_id) ?? item.subscription_id,
        reason: reasonText(item.reason) ?? item.reason,
      })
    }
  }
  return { updated, failed }
}

interface EpisodeRange {
  min_episode?: number | null
  max_episode?: number | null
  exclude_episodes?: number[]
}

interface Selection {
  mode?: unknown
  seasons?: unknown
  include_specials?: unknown
  episode_ranges?: unknown
}

/**
 * 这一集在不在订阅的选集范围里，规则同后端 normalize_selection：all 是全部季（特别篇看 include_specials），
 * explicit 只算列出的季；每季可以有起止集（含端点）和排除集，排除优先。
 */
export function inSelection(selection: Selection, season: number, episode: number): boolean {
  const seasons = Array.isArray(selection.seasons) ? selection.seasons : []
  if (selection.mode === 'explicit') {
    if (!seasons.includes(season)) return false
  } else if (season === 0 && selection.include_specials !== true) {
    return false
  }
  const ranges = isRecord(selection.episode_ranges) ? selection.episode_ranges : {}
  const range = ranges[String(season)] as EpisodeRange | undefined
  if (!range) return true
  if (range.exclude_episodes?.includes(episode)) return false
  if (typeof range.min_episode === 'number' && episode < range.min_episode) return false
  if (typeof range.max_episode === 'number' && episode > range.max_episode) return false
  return true
}

export type CellState =
  | 'strm'
  | 'saved'
  | 'strm_failed'
  | 'unknown'
  | 'waiting'
  | 'missing'
  | 'excluded'

const CELL_LABELS: Record<CellState, string> = {
  strm: '已有 STRM',
  saved: '已保存',
  strm_failed: 'STRM 没生成',
  unknown: '待核实',
  waiting: '还没播出',
  missing: '缺失',
  excluded: '不在选集范围',
}

/** 图例里的顺序 */
export const CELL_STATES: readonly CellState[] = [
  'strm',
  'saved',
  'strm_failed',
  'unknown',
  'waiting',
  'missing',
  'excluded',
]

export function cellLabel(state: CellState): string {
  return CELL_LABELS[state]
}

/** 季集矩阵的一格。后端只返回有记录的集，没有记录又在范围内的算缺失 */
export function cellState(
  item: SubscriptionItemView | undefined,
  selected: boolean,
): { state: CellState; label: string } {
  const state = cellOf(item, selected)
  return { state, label: CELL_LABELS[state] }
}

function cellOf(item: SubscriptionItemView | undefined, selected: boolean): CellState {
  if (!item) return selected ? 'missing' : 'excluded'
  if (item.acquisition_state === 'verified') {
    if (item.artifact_state === 'committed') return 'strm'
    return item.artifact_state === 'failed' ? 'strm_failed' : 'saved'
  }
  if (item.acquisition_state === 'unknown') return 'unknown'
  if (item.acquisition_state === 'waiting') return 'waiting'
  return selected ? 'missing' : 'excluded'
}

const VALIDATION: Record<string, Labeled> = {
  valid: { label: '有效', tone: 'success' },
  invalid: { label: '失效', tone: 'danger' },
  transient: { label: '暂时访问不了', tone: 'warning' },
  unchecked: { label: '还没核验', tone: 'neutral' },
}

/**
 * 原因码里错误表没有的：自选来源核验（application/usecases/media_workflows/search.py）、
 * 批量运行的跳过原因（subscriptions.py 的 _apply_batch_item）、
 * 搜索来源的结果和排除原因（search/policy.py、各来源）、候选的决定原因（search/selector.py）
 */
const REASONS: Record<string, string> = {
  SHARE_EMPTY: '分享里没有文件',
  MAGNET_BTIH_REQUIRED: '磁力链接缺少 btih',
  RESOURCE_LINK_UNSUPPORTED: '不支持这种链接',
  SUBSCRIPTION_NOT_ACTIVE: '订阅已不在启用状态',
  // 搜索来源
  SEARCH_AUTH_REQUIRED: '要先登录',
  SEARCH_NOT_CONFIGURED: '没有配置',
  TELEGRAM_CHANNELS_NOT_CONFIGURED: '还没选 TG 频道',
  SESSION_IDENTITY_CHANGED: '登录的账号变了',
  SEARCH_SDK_REQUIRED: '缺少运行组件',
  SEARCH_PROTOCOL_UNVERIFIED: '接口还没核对过，先不用',
  SEARCH_HIT_BUDGET_EXCEEDED: '结果太多，只取了一部分',
  SEARCH_BUDGET_EXCEEDED: '到了时间上限，只搜了一部分',
  CRAWLER_POOL_UNAVAILABLE: '采集库不可用',
  SOURCE_DISABLED: '来源已关闭',
  SOURCE_REMOVED: '来源已移除',
  // 保存订阅设置时的来源提醒（application/usecases/subscription_entrypoints.py 的 normalize_legacy_search）
  SEARCH_CHANNEL_UNAVAILABLE: '频道没配好，跳过了',
  SEARCH_SOURCE_UNSUPPORTED: '不支持这个来源，跳过了',
  UPSTREAM_TIMEOUT: '上游超时',
  SOURCE_REVISION_CHANGED: '核验期间链接被改过',
  // 候选
  MEDIA_IDENTITY_MISMATCH: '不是这部作品（TMDB ID 对不上）',
  MEDIA_TITLE_MISMATCH: '片名对不上',
  MEDIA_YEAR_MISMATCH: '年份对不上',
  MEDIA_EPISODE_EVIDENCE_REQUIRED: '看不出是哪几集',
  EPISODE_OUTSIDE_SELECTION: '不在选集范围',
  FILE_CROSSES_EPISODE_SELECTION: '同一个文件里有选集范围外的集',
  ALREADY_VERIFIED: '这几集已经有了',
  QUALITY_EXCLUDED_KEYWORD: '命中排除项',
  QUALITY_RESOLUTION_UNKNOWN: '看不出分辨率',
  QUALITY_RESOLUTION_BELOW_MINIMUM: '分辨率低于下限',
  RAPID_DISABLED_BY_POLICY: '要跨网盘秒传，订阅没开秒传',
  SOURCE_PROVIDER_UNAVAILABLE: '这个网盘不在允许的来源里',
  RESOURCE_KIND_FILTERED: '这类资源不在允许的范围',
  RESOURCE_KIND_UNKNOWN: '认不出链接类型',
  RESOURCE_ACCESS_REQUIRED: '要解锁或登录才能用',
  MAGNET_EVIDENCE_MISSING: '磁力缺少 infohash',
  FILE_EXTENSION_FILTERED: '扩展名不在允许的范围',
  FILE_SIZE_UNKNOWN: '不知道文件大小（设了大小范围）',
  FILE_SIZE_FILTERED: '大小不在范围内',
  SHARE_VERIFICATION_UNAVAILABLE: '现在没法检查分享内容',
  SHARE_VERIFICATION_INCOMPLETE: '分享内容没检查完',
  SHARE_VERIFICATION_TIMEOUT: '检查分享内容超时',
  SEARCH_VALIDATION_BUDGET_EXCEEDED: '验链次数用完了，没检查',
}

export function sourceValidation(
  source: Pick<ManualSourceView, 'validation_state' | 'reason'>,
): Labeled & { reason: string | null } {
  const state = source.validation_state ?? 'unchecked'
  const view = VALIDATION[state] ?? { label: state, tone: 'neutral' }
  return { ...view, reason: reasonText(source.reason) }
}

const DECISIONS: Record<SearchCandidate['decision'], Labeled> = {
  accepted: { label: '采用', tone: 'success' },
  rejected: { label: '不用', tone: 'neutral' },
  review: { label: '待确认', tone: 'warning' },
  unavailable: { label: '不可用', tone: 'danger' },
}

export function candidateDecision(decision: SearchCandidate['decision']): Labeled {
  return DECISIONS[decision] ?? { label: decision, tone: 'neutral' }
}

/** 搜索来源（services/media_workflows/config.py 的 SourceId） */
const SEARCH_SOURCES: Record<string, string> = {
  tg_public: 'TG 公开频道',
  tg_private: 'TG 私有频道',
  pansou: '盘搜',
  re0: 'HDHive',
  dian115: '点 115',
  crawler: '采集库',
  manual: '自选链接',
}

export function searchSourceLabel(id: string): string {
  return SEARCH_SOURCES[id] ?? id
}

/** PATCH /config 改了搜索来源时的 warnings[]：source 是来源 ID，认不出的来源写成「#第几个」 */
export function sourceWarningText(warning: { source: string; code: string }): string {
  const position = /^#(\d+)$/.exec(warning.source)
  const source = position ? `第 ${position[1]} 个来源` : searchSourceLabel(warning.source)
  return `${source}：${reasonText(warning.code)}`
}

const BATCH_RUN: Record<string, Labeled> = {
  created: { label: '已新建一轮', tone: 'success' },
  reused: { label: '复用进行中的一轮', tone: 'info' },
  skipped: { label: '跳过', tone: 'neutral' },
  failed: { label: '失败', tone: 'danger' },
}

export function batchRunItemView(item: BatchRunItem): Labeled & { reason: string | null } {
  const view = item.status
    ? (BATCH_RUN[item.status] ?? { label: item.status, tone: 'neutral' })
    : null
  return { ...(view ?? { label: '处理中', tone: 'info' }), reason: reasonText(item.reason) }
}

/** 原因码的说法：先查上面的表，再查错误表，都没有就原样显示 */
export function reasonText(code: string | null | undefined): string | null {
  if (!code) return null
  return REASONS[code] ?? codeTitle(code) ?? code
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}
