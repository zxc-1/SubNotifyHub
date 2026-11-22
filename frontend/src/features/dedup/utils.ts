// features/dedup/utils.ts —— 纯函数工具：cron / size / time / 状态

import type { ScanStatus } from './api'

// ============ format ============

const pad = (n: number): string => (n < 10 ? `0${n}` : `${n}`)

export function formatBytes(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(Number(n))) return '—'
  const v = Math.abs(Number(n))
  if (v < 1024) return `${v.toFixed(0)} B`
  const units = ['KB', 'MB', 'GB', 'TB', 'PB']
  let x = v / 1024
  let i = 0
  while (x >= 1024 && i < units.length - 1) {
    x /= 1024
    i++
  }
  return `${x.toFixed(x >= 100 ? 0 : x >= 10 ? 1 : 2)} ${units[i]}`
}

export function formatNumber(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(Number(n))) return '—'
  return Number(n).toLocaleString('en-US')
}

export function relativeTime(ts: number | string | null | undefined): string {
  if (!ts) return '从未'
  const tnum = typeof ts === 'string' ? Date.parse(ts) : Number(ts)
  if (!tnum || isNaN(tnum)) return '—'
  const t = tnum < 1e12 ? tnum * 1000 : tnum
  const diff = Date.now() - t
  if (diff < 0) return '稍后'
  const sec = Math.floor(diff / 1000)
  if (sec < 30) return '刚刚'
  if (sec < 60) return `${sec} 秒前`
  const min = Math.floor(sec / 60)
  if (min < 60) return `${min} 分钟前`
  const h = Math.floor(min / 60)
  if (h < 24) return `${h} 小时前`
  const d = Math.floor(h / 24)
  if (d < 7) return `${d} 天前`
  const dt = new Date(t)
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}`
}

export function formatDateTime(ts: number | string | null | undefined): string {
  if (!ts) return ''
  const tnum = typeof ts === 'string' ? Date.parse(ts) : Number(ts)
  if (!tnum || isNaN(tnum)) return ''
  const t = tnum < 1e12 ? tnum * 1000 : tnum
  const d = new Date(t)
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

// ============ scan helpers ============

export const TERMINAL_SCAN_STATES = new Set(['completed', 'failed', 'cancelled', 'done', 'error'])

export function isTerminalScan(status: ScanStatus | null | undefined): boolean {
  if (!status) return false
  return TERMINAL_SCAN_STATES.has(String(status.status ?? '').toLowerCase())
}

export function scanProgress(status: ScanStatus | null | undefined): number {
  if (!status || !status.total || status.total <= 0) return 0
  const ratio = (status.scanned ?? 0) / status.total
  return Math.max(0, Math.min(100, ratio * 100))
}

export function isScanIndeterminate(status: ScanStatus | null | undefined): boolean {
  if (!status || isTerminalScan(status)) return false
  return !status.total || status.total <= 0
}

/** STRM 的「文件名」是 MediaHelp 播放 URL，可读文件名在它的 fileName 参数里；不是这种 URL 时返回 null */
export function extractMediaHelpFileName(value: unknown): string | null {
  const raw = String(value ?? '').trim()
  if (!raw || !raw.includes('fileName=')) return null
  const query = raw.includes('?') ? raw.slice(raw.indexOf('?') + 1) : raw
  try {
    const fileName = new URLSearchParams(query).get('fileName')?.trim()
    return fileName || null
  } catch {
    return null
  }
}

export function matchTypeLabel(matchType: string | null | undefined): string {
  if (matchType === 'exact') return '完全相同'
  if (matchType === 'media_id') return '同一作品'
  if (matchType === 'similarity') return '相似'
  return matchType ? String(matchType) : ''
}

// ============ cron parser ============

interface FieldRange {
  name: 'minute' | 'hour' | 'dom' | 'month' | 'dow'
  min: number
  max: number
}

const FIELD_RANGES: FieldRange[] = [
  { name: 'minute', min: 0, max: 59 },
  { name: 'hour', min: 0, max: 23 },
  { name: 'dom', min: 1, max: 31 },
  { name: 'month', min: 1, max: 12 },
  { name: 'dow', min: 0, max: 7 },
]

function parseToken(tok: string, range: FieldRange): Set<number> {
  const result = new Set<number>()
  for (const part of String(tok).split(',')) {
    let step = 1
    let body = part
    if (part.includes('/')) {
      const [b, s] = part.split('/')
      body = b
      step = parseInt(s, 10)
      if (!Number.isFinite(step) || step <= 0) throw new Error(`invalid step: ${part}`)
    }
    let lo: number
    let hi: number
    if (body === '*' || body === '') {
      lo = range.min
      hi = range.max
    } else if (body.includes('-')) {
      const [a, b] = body.split('-').map((x) => parseInt(x, 10))
      if (!Number.isFinite(a) || !Number.isFinite(b)) throw new Error(`invalid range: ${part}`)
      lo = a
      hi = b
    } else {
      const v = parseInt(body, 10)
      if (!Number.isFinite(v)) throw new Error(`invalid token: ${part}`)
      lo = v
      hi = v
    }
    if (lo < range.min || hi > range.max || lo > hi) {
      if (range.name === 'dow' && hi === 7) {
        for (let i = lo; i <= 6; i++) result.add(i)
        result.add(0)
        continue
      }
      throw new Error(`out of range [${range.min}-${range.max}]: ${part}`)
    }
    for (let i = lo; i <= hi; i += step) {
      if (range.name === 'dow' && i === 7) result.add(0)
      else result.add(i)
    }
  }
  return result
}

export interface CronParseResult {
  valid: boolean
  error?: string
  fields?: Array<Set<number>>
}

export function parseCron(expr: string): CronParseResult {
  if (!expr || typeof expr !== 'string') return { valid: false, error: '空表达式' }
  const tokens = expr.trim().split(/\s+/)
  if (tokens.length !== 5) return { valid: false, error: '应为 5 个字段 (分 时 日 月 周)' }
  const fields: Array<Set<number>> = []
  try {
    for (let i = 0; i < 5; i++) {
      fields.push(parseToken(tokens[i], FIELD_RANGES[i]))
    }
  } catch (e) {
    return { valid: false, error: e instanceof Error ? e.message : String(e) }
  }
  return { valid: true, fields }
}

export function nextTrigger(expr: string, fromDate: Date = new Date()): Date | null {
  const parsed = parseCron(expr)
  if (!parsed.valid || !parsed.fields) return null
  const [minutes, hours, doms, months, dows] = parsed.fields
  const cur = new Date(fromDate.getTime())
  cur.setSeconds(0, 0)
  cur.setMinutes(cur.getMinutes() + 1)
  const limit = new Date(cur.getTime() + 366 * 24 * 60 * 60 * 1000)
  while (cur < limit) {
    const m = cur.getMonth() + 1
    if (!months.has(m)) {
      cur.setMonth(cur.getMonth() + 1, 1)
      cur.setHours(0, 0, 0, 0)
      continue
    }
    const dom = cur.getDate()
    const dow = cur.getDay()
    const domStarred = doms.size === 31
    const dowStarred = dows.size === 7
    let dayMatch: boolean
    if (domStarred && dowStarred) dayMatch = true
    else if (domStarred) dayMatch = dows.has(dow)
    else if (dowStarred) dayMatch = doms.has(dom)
    else dayMatch = doms.has(dom) || dows.has(dow)
    if (!dayMatch) {
      cur.setDate(cur.getDate() + 1)
      cur.setHours(0, 0, 0, 0)
      continue
    }
    const h = cur.getHours()
    if (!hours.has(h)) {
      cur.setHours(cur.getHours() + 1, 0, 0, 0)
      continue
    }
    const min = cur.getMinutes()
    if (!minutes.has(min)) {
      cur.setMinutes(cur.getMinutes() + 1, 0, 0)
      continue
    }
    return new Date(cur.getTime())
  }
  return null
}

export interface CronDescribe {
  ok: boolean
  error?: string
  /** 下次触发的绝对时间字符串（YYYY-MM-DD HH:mm） */
  absolute?: string
  /** 相对描述：今天 HH:mm / 明天 HH:mm / N 天后 HH:mm */
  relative?: string
}

export function describeNext(expr: string, fromDate: Date = new Date()): CronDescribe {
  const parsed = parseCron(expr)
  if (!parsed.valid) return { ok: false, error: parsed.error }
  const next = nextTrigger(expr, fromDate)
  if (!next) return { ok: false, error: '未来 365 天内无匹配' }
  const sameDay =
    next.getFullYear() === fromDate.getFullYear() &&
    next.getMonth() === fromDate.getMonth() &&
    next.getDate() === fromDate.getDate()
  const tomorrow = new Date(fromDate.getTime() + 86_400_000)
  const isTomorrow =
    next.getFullYear() === tomorrow.getFullYear() &&
    next.getMonth() === tomorrow.getMonth() &&
    next.getDate() === tomorrow.getDate()
  const hm = `${pad(next.getHours())}:${pad(next.getMinutes())}`
  let relative: string
  if (sameDay) {
    relative = `今天 ${hm}`
  } else if (isTomorrow) {
    relative = `明天 ${hm}`
  } else {
    const diffDays = Math.round((next.getTime() - fromDate.getTime()) / 86_400_000)
    relative = `${diffDays} 天后 ${hm}`
  }
  const absolute = `${next.getFullYear()}-${pad(next.getMonth() + 1)}-${pad(next.getDate())} ${hm}`
  return { ok: true, absolute, relative }
}

// ============ deep clone ============

export function deepClone<T>(v: T): T {
  return JSON.parse(JSON.stringify(v ?? null)) as T
}
