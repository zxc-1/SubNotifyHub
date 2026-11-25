// features/crawler/utils.ts —— 纯函数：时间/频率/状态/分页

import type { Poster, Task, TaskFreq, TaskHealth } from './api'

export function fmtFreq(freq: TaskFreq | undefined): string {
  if (!freq || freq === 'manual') return '仅手动'
  if (freq === 'hourly') return '每小时'
  if (freq === 'daily') return '每天'
  if (freq === 'weekly') return '每周'
  if (freq === '6h') return '6 小时'
  if (freq === '12h') return '12 小时'
  return String(freq)
}

const FREQ_MS: Record<string, number> = {
  hourly: 3600 * 1000,
  '6h': 6 * 3600 * 1000,
  '12h': 12 * 3600 * 1000,
  daily: 86_400 * 1000,
  weekly: 7 * 86_400 * 1000,
}

export function nextRunStr(freq: TaskFreq | undefined): string {
  if (!freq || freq === 'manual') return '仅手动'
  const ms = FREQ_MS[String(freq)]
  if (!ms) return '—'
  const next = Date.now() + ms
  return formatTime(next)
}

export function formatTime(ts: number | string | null | undefined): string {
  if (!ts) return '—'
  const t = typeof ts === 'string' ? Date.parse(ts) : Number(ts)
  if (!Number.isFinite(t)) return '—'
  const ms = t < 1e12 ? t * 1000 : t
  const diff = Date.now() - ms
  if (diff < 0) {
    return shortDateTime(ms)
  }
  const sec = Math.floor(diff / 1000)
  if (sec < 60) return `${sec} 秒前`
  const min = Math.floor(sec / 60)
  if (min < 60) return `${min} 分钟前`
  const h = Math.floor(min / 60)
  if (h < 24) return `${h} 小时前`
  const d = Math.floor(h / 24)
  if (d < 7) return `${d} 天前`
  return shortDateTime(ms)
}

function shortDateTime(ms: number): string {
  const d = new Date(ms)
  const pad = (n: number): string => (n < 10 ? `0${n}` : `${n}`)
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export function taskStatus(task: Task): TaskHealth {
  return String(task.healthStatus || task.runStatus || '').toLowerCase() as TaskHealth
}

export function taskBucket(task: Task): 'ok' | 'warn' | 'err' | 'idle' {
  const s = taskStatus(task)
  const hasShared = Boolean(task.healthStatus || task.runStatus)
  if (!task.enabled || s === 'idle') return 'idle'
  if (s === 'failed') return 'err'
  if (s === 'running') return 'warn'
  if (['success', 'ready'].includes(s) || (!hasShared && task.lastOk)) return 'ok'
  return 'idle'
}

export function statusLabel(bucket: 'ok' | 'warn' | 'err' | 'idle'): string {
  if (bucket === 'ok') return '运行'
  if (bucket === 'warn') return '运行中'
  if (bucket === 'err') return '失败'
  return '暂停'
}

export function healthScore(task: Task): number | null {
  const bucket = taskBucket(task)
  if (bucket === 'idle') return null
  if (bucket === 'warn') return 60
  return task.lastOk ? Math.min(100, 80 + (task.lastCount ?? 0)) : 0
}

export function canDeliver(p: Poster): boolean {
  return p.status === 'new' || p.status === 'failed'
}

export function deliverLabel(p: Poster): string {
  if (p.status === 'delivered') return '已投递'
  if (p.status === 'queued') return '投递中'
  if (p.status === 'failed') return '重投'
  return '一键投递'
}

// 第三方 provider 展示名：canonical id → 品牌大小写（javdb → JavDB）。
// 番号眉标（详情弹层）与右列来源行共用，避免各自维护一份映射。未知 provider 原样返回。
const PROVIDER_LABELS: Record<string, string> = {
  avwiki: 'AV-Wiki',
  fc2: 'FC2',
  javdb: 'JavDB',
  javbus: 'JavBus',
}
export function providerDisplayLabel(provider: string | null | undefined): string {
  const p = String(provider ?? '').trim()
  if (!p) return ''
  return PROVIDER_LABELS[p.toLowerCase()] ?? p
}

// 番号形态：字母数字段 + 至少一节 `-字母数字`（如 FC2-PPV-4886228 / SIRO-5646）。
// 要求至少一个连字符段，避免误吞正文里的纯词（如 AKAI）。
const NUMBER_LIKE = /^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+/
const LEADING_BRACKET = /^\[[^\]]*\]/
const LEADING_PAREN = /^\([^)]*\)/

/**
 * 海报卡标题清洗：卡片已独立展示 number/source chip，标题开头的
 * `番号 [BT](来源)(番号)` 属冗余噪声。只从开头连续剥离标记块（番号 / [..] / (..)），
 * 一旦遇到真实正文即停，绝不误删正文中的括号（如 AKAI(22)）。
 * 剥离后为空则回退原始标题，避免把仅由标记构成的标题清成空串。
 */
export function displayTitle(title: string | null | undefined, number?: string): string {
  const raw = (title ?? '').trim()
  if (!raw) return ''
  const num = (number ?? '').trim().toLowerCase()
  let rest = raw
  // 循环剥离开头标记块；每轮至多命中一种，命中即消费并去掉前导空白后重试。
  for (;;) {
    let matched = ''
    if (num && rest.toLowerCase().startsWith(num)) {
      matched = rest.slice(0, num.length)
    } else {
      const m = LEADING_BRACKET.exec(rest) ?? LEADING_PAREN.exec(rest) ?? NUMBER_LIKE.exec(rest)
      if (m) matched = m[0]
    }
    if (!matched) break
    rest = rest.slice(matched.length).replace(/^[\s·・、,，-]+/, '')
  }
  return rest || raw
}

// 标准番号形态：字母前缀 + 数字段（SIRO-5646 / DASS-00914）。FC2 长 ID 另行放过。
const STANDARD_NUMBER = /^([A-Za-z]{2,8})[\s_-]*(\d{2,6})$/
const NUMBER_SEPARATORS = /[,，、/|;；]+/

/**
 * 番号 chip 收敛：number 字段可能是逗号双写法（DASS-914, DASS-00914）或过量前导零
 * （x1080x 五位补零）。取首个番号并做前导零归一（去零后保底三位），镜像后端
 * numbering._normalize_digits，让卡片只显示一个干净主番号。
 * 非标准番号 / FC2 长 ID / 无法解析的串原样返回；空输入回退空串。
 */
export function primaryNumber(value: string | null | undefined): string {
  const raw = String(value ?? '').trim()
  if (!raw) return ''
  const first = raw.split(NUMBER_SEPARATORS)[0]?.trim() ?? ''
  if (!first) return ''
  const m = STANDARD_NUMBER.exec(first)
  if (!m) return first
  const digits = String(Number.parseInt(m[2], 10)).padStart(3, '0')
  return `${m[1].toUpperCase()}-${digits}`
}

// rank 评分码 → 用户可见中文文案。后端 candidate_ranker 吐裸码，前端展示需中文化。
const RANK_REASON_LABELS: Readonly<Record<string, string>> = {
  '4k': '4K 画质',
  '1080p': '1080P 高清',
  '720p': '720P',
  subtitle: '中文字幕',
  uncensored: '无码',
  size: '体积占优',
  emby: '已入库',
  missing_magnet: '缺磁力',
}

// delivery_status:<code> 的 code → 文案。
const DELIVERY_STATUS_LABELS: Readonly<Record<string, string>> = {
  delivered: '已投递',
  queued: '投递中',
  failed: '投递失败',
}

/** 单个 reason 码 → 中文文案；未知码原样返回，不臆造也不丢弃。 */
function rankReasonLabel(code: string): string {
  const c = code.trim()
  if (!c) return ''
  if (c.startsWith('delivery_status:')) {
    const sub = c.slice('delivery_status:'.length).toLowerCase()
    return DELIVERY_STATUS_LABELS[sub] ?? `投递状态：${sub}`
  }
  return RANK_REASON_LABELS[c.toLowerCase()] ?? c
}

/** rank 候选 reasons 数组 → 展示串；空/非数组回退「基础候选」。 */
export function rankReasonsText(reasons: string[] | undefined): string {
  if (!Array.isArray(reasons) || reasons.length === 0) return '基础候选'
  const parts = reasons.map(rankReasonLabel).filter(Boolean)
  return parts.length ? parts.join(' · ') : '基础候选'
}

// 毫秒 / 秒 / ISO 字符串 → 毫秒；空值与无法解析返回 NaN（0 视为空，与 formatTime 一致）。
function toMs(ts: number | string | null | undefined): number {
  if (!ts) return Number.NaN
  const t = typeof ts === 'string' ? Date.parse(ts) : Number(ts)
  if (!Number.isFinite(t)) return Number.NaN
  return t < 1e12 ? t * 1000 : t
}

/**
 * 海报卡用的紧凑相对时间：不带「前」字（卡宽有限，避免挤掉番号），
 * 一周以上给日期（同年 MM-DD，跨年 YYYY-MM）。无效时间返回空串，卡片直接不显示。
 */
export function ageShort(ts: number | string | null | undefined, now: number = Date.now()): string {
  const ms = toMs(ts)
  if (!Number.isFinite(ms)) return ''
  const diff = now - ms
  if (diff < 60_000) return '刚刚'
  const min = Math.floor(diff / 60_000)
  if (min < 60) return `${min} 分钟`
  const h = Math.floor(min / 60)
  if (h < 24) return `${h} 小时`
  const d = Math.floor(h / 24)
  if (d < 7) return `${d} 天`
  const dt = new Date(ms)
  const pad = (n: number): string => String(n).padStart(2, '0')
  if (dt.getFullYear() === new Date(now).getFullYear()) return `${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}`
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}`
}

export interface PosterDayGroup<T> {
  key: string
  /** 完整说法，读屏用：今天 / 昨天 / 11月2日 周一 / 2025年12月31日 / 时间未知 */
  label: string
  /** 日历牌上的三段：顶部小字、中间大数字、星期 */
  top: string
  big: string
  weekday: string
  items: T[]
}

const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']

/**
 * 海报墙按入库那天分组（本地时区）。只合并相邻的同一天：服务端按时间排序，
 * 正常每天只出现一段；没有时间的归到最后的「时间未知」。
 */
export function groupPostersByDay<T extends { ts?: unknown }>(items: readonly T[], now: number = Date.now()): PosterDayGroup<T>[] {
  const today = new Date(now)
  today.setHours(0, 0, 0, 0)
  const groups: PosterDayGroup<T>[] = []
  const unknown: T[] = []
  for (const item of items) {
    const raw = item.ts
    const ms = typeof raw === 'number' || typeof raw === 'string' ? toMs(raw) : NaN
    if (!Number.isFinite(ms) || ms <= 0) {
      unknown.push(item)
      continue
    }
    const d = new Date(ms)
    d.setHours(0, 0, 0, 0)
    const day = `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`
    const last = groups[groups.length - 1]
    if (last && last.key.split('#')[0] === day) {
      last.items.push(item)
      continue
    }
    const diffDays = Math.round((today.getTime() - d.getTime()) / 86_400_000)
    let label: string
    if (diffDays === 0) label = '今天'
    else if (diffDays === 1) label = '昨天'
    else if (d.getFullYear() === today.getFullYear()) label = `${d.getMonth() + 1}月${d.getDate()}日 ${WEEKDAYS[d.getDay()]}`
    else label = `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日`
    const repeat = groups.filter((g) => g.key.split('#')[0] === day).length
    const top =
      diffDays === 0
        ? '今天'
        : diffDays === 1
          ? '昨天'
          : d.getFullYear() === today.getFullYear()
            ? `${d.getMonth() + 1}月`
            : `${d.getFullYear()}年${d.getMonth() + 1}月`
    groups.push({
      key: repeat ? `${day}#${repeat}` : day,
      label,
      top,
      big: String(d.getDate()),
      weekday: WEEKDAYS[d.getDay()],
      items: [item],
    })
  }
  if (unknown.length) groups.push({ key: 'unknown', label: '时间未知', top: '时间未知', big: '—', weekday: '', items: unknown })
  return groups
}

export type PosterPill = 'lib' | 'queued' | 'failed' | 'delivered'

/** 卡片角标：一张卡最多一个。已入库优先于投递状态；「新」是默认态，不打标。 */
export function posterPill(p: Pick<Poster, 'status' | 'emby'>): PosterPill | null {
  if (p.emby) return 'lib'
  switch (p.status) {
    case 'queued':
      return 'queued'
    case 'failed':
      return 'failed'
    case 'delivered':
      return 'delivered'
    default:
      return null
  }
}

const DELIVER_TARGET_NAMES: Readonly<Record<string, string>> = { '115': '115', cd2: 'CloudDrive2' }

/** settings.defaults.target → 展示名；未知目标返回空串，调用方回退通用文案。 */
export function deliverTargetName(target: string | null | undefined): string {
  return DELIVER_TARGET_NAMES[String(target ?? '').trim().toLowerCase()] ?? ''
}

/** 详情主按钮文案：写明投递目标；已投递 / 投递中显示当前状态。卡片 title 仍用 deliverLabel。 */
export function deliverCtaLabel(p: Pick<Poster, 'status'>, targetName: string): string {
  if (p.status === 'delivered') return '已投递'
  if (p.status === 'queued') return '投递中'
  const verb = p.status === 'failed' ? '重新投递' : '投递'
  return targetName ? `${verb}到 ${targetName}` : verb
}

export type TaskState = 'ok' | 'running' | 'fail' | 'off' | 'pending'

/**
 * 任务卡状态，对齐 run_view_service.build_task_run_view：未启用一律 off；
 * 启用但 runStatus=never 是「等待首次运行」（pending），不能误标成暂停。
 * 缺共享状态字段的旧数据按 lastRun / lastOk 推断。
 */
export function taskState(task: Task): TaskState {
  if (!task.enabled) return 'off'
  const health = taskStatus(task)
  if (!health) {
    if (!task.lastRun) return 'pending'
    return task.lastOk === false ? 'fail' : 'ok'
  }
  if (health === 'running') return 'running'
  if (health === 'failed') return 'fail'
  if (health === 'idle') return 'off'
  if (String(task.runStatus ?? '').toLowerCase() === 'never') return 'pending'
  return 'ok'
}

/** 正在抓取的已运行时长：不到 1 分钟写「刚开始」（含时钟偏差造成的负数），1 小时内写分钟，再长写小时和分（整点省掉分）。 */
export function formatElapsed(ms: number): string {
  const min = Number.isFinite(ms) ? Math.floor(ms / 60_000) : 0
  if (min < 1) return '刚开始'
  if (min < 60) return `${min} 分钟`
  const h = Math.floor(min / 60)
  const m = min % 60
  return m ? `${h} 小时 ${m} 分` : `${h} 小时`
}

/** live_run.progress_text 形如「2 / 3」：已完成作业 / 总作业（run_view_service.build_live_run_payload）。 */
export function parseJobProgress(text: string | null | undefined): { done: number; total: number } | null {
  const m = /(\d+)\s*\/\s*(\d+)/.exec(String(text ?? ''))
  if (!m) return null
  const total = Number(m[2])
  if (!total) return null
  return { done: Math.min(Number(m[1]), total), total }
}

/** 简单分页器：返回当前页的页号数组（含 '…' 占位符） */
export function paginate(current: number, total: number): Array<number | '…'> {
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1)
  const pages: Array<number | '…'> = [1]
  if (current > 4) pages.push('…')
  const lo = Math.max(2, current - 1)
  const hi = Math.min(total - 1, current + 1)
  for (let i = lo; i <= hi; i++) pages.push(i)
  if (current < total - 3) pages.push('…')
  pages.push(total)
  return pages
}
