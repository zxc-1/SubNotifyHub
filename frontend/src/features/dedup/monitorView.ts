// features/dedup/monitorView.ts —— 入库监控记录的展示模型（待确认卡片 / 处理记录 / 统计 / 24 小时分布共用）
// 后端只给新文件路径、已有版本路径和 Emby 的 Name；片名、剧名、集号、版本标签都在这里翻译成人话。
// 口径依据 services/dedup/services/ingest_monitor.py：策略只改记录，不移动、不删除文件。
import { parseQuality, parseTitleYear, type QualityTags } from '@/features/media/quality'
import type { DedupMediaInfo, MonitorLog, MonitorStrategy } from './api'
import { mediaKeyOf } from './groupView'

export const STRATEGIES: Array<{ value: MonitorStrategy; label: string; desc: string }> = [
  { value: 'notify', label: '仅通知', desc: '只记一笔，并按通知设置发 Telegram 提醒，不做其他处理' },
  { value: 'merge', label: '自动合并', desc: '自动比较评分：新文件更好时，之后的重复改跟它比较；记为「已合并」' },
  { value: 'keep_best', label: '自动留最佳', desc: '与自动合并的判断相同，只是记为「保留新版 / 保留旧版」' },
  { value: 'pending', label: '加入待确认', desc: '先放进「待确认」，由你决定保留哪个版本' },
]

export function strategyLabel(strategy: string | null | undefined): string {
  return STRATEGIES.find((s) => s.value === strategy)?.label ?? '仅通知'
}

/** 推荐阈值换成「分」：score_threshold × 10，对应后端 score_diff > threshold × 10（质量分满分 100） */
export function thresholdPoints(threshold: number | null | undefined): string {
  const pts = Math.round(Number(threshold ?? 0.8) * 100) / 10
  return `${Number.isInteger(pts) ? pts : pts.toFixed(1)} 分`
}

// ============ 时间 ============

const HAS_ZONE = /(?:Z|[+-]\d{2}:?\d{2})$/i

/** 记录时间（毫秒）。没带时区的按 UTC，与后端 parse_iso_datetime_utc 一致；秒 / 毫秒数字都认 */
export function logTime(l: MonitorLog): number | null {
  const raw = l.timestamp ?? l.ts
  if (raw == null || raw === '') return null
  let t: number
  if (typeof raw === 'number' || /^\d+(?:\.\d+)?$/.test(String(raw))) {
    const n = Number(raw)
    t = n < 1e12 ? n * 1000 : n
  } else {
    const s = String(raw).trim().replace(' ', 'T')
    t = Date.parse(s.includes('T') && !HAS_ZONE.test(s) ? `${s}Z` : s)
  }
  return Number.isFinite(t) && t > 0 ? t : null
}

// ============ 片名 / 集号 ============

const SXXEXX = /(?:^|[^A-Z0-9])S(\d{1,3})[\s._-]*E(\d{1,4})(?![0-9])/i
const CN_EPISODE = /第\s*(\d{1,4})\s*[集话話]/
const SEASON_DIR = /^(?:season\s*\d{1,3}|s\d{1,3}|specials?|第\s*\S{1,3}\s*季)$/i
const EPISODE_ONLY = /^(?:第\s*\d{1,4}\s*[集话話]|S\d{1,3}\s*E\d{1,4}|E\d{1,4}|\d{1,4})$/i
// 媒体库目录里给刮削器看的 id 标签：{tmdb-100088}、[tmdbid=210024]、[imdbid-tt…]
const ID_TAG = /[{[][^}\]]*(?:tmdb|imdb|tvdb)[^}\]]*[}\]]/gi

const basename = (p: string | null | undefined) => String(p ?? '').split('/').pop() ?? ''
const dirParts = (p: string | null | undefined) => String(p ?? '').split('/').filter(Boolean).slice(0, -1)
const pad2 = (n: string) => n.padStart(2, '0')

/** 集号标签：「S01E12 · 第 12 集」；只有「第N集」写法时只给中文；电影返回空串 */
export function logEpisode(l: MonitorLog): string {
  const fromKey = mediaKeyOf(l).match(/\|S(\d{1,3})E(\d{1,4})$/i)
  const m = fromKey ?? basename(l.file_path).match(SXXEXX) ?? String(l.file_name ?? '').match(SXXEXX)
  if (m) return `S${pad2(m[1])}E${pad2(m[2])} · 第 ${Number(m[2])} 集`
  const cn = basename(l.file_path).match(CN_EPISODE) ?? String(l.file_name ?? '').match(CN_EPISODE)
  return cn ? `第 ${Number(cn[1])} 集` : ''
}

function isTvLog(l: MonitorLog, info: DedupMediaInfo | undefined, episode: string): boolean {
  const key = mediaKeyOf(l)
  return !!episode || /\|(?:S\d+E\d+|group:.*|tv)$/i.test(key) || (!!info?.matched && info.kind === 'tv')
}

function parseDir(dir: string | undefined): { title: string; year: number | null } | null {
  const cleaned = String(dir ?? '').replace(ID_TAG, '').replace(/\s+/g, ' ').trim()
  return cleaned ? parseTitleYear(cleaned) : null
}

/** 剧集剧名：标准结构「剧名/Season 1/文件」取季目录上一层；文件名能解析出剧名就用文件名；最后退到上一层目录 */
function seriesTitle(l: MonitorLog): { title: string; year: number | null } | null {
  const dirs = dirParts(l.file_path)
  if (dirs.length >= 2 && SEASON_DIR.test(dirs[dirs.length - 1])) return parseDir(dirs[dirs.length - 2])
  const fromFile = parseTitleYear(basename(l.file_path))
  if (fromFile.title && !EPISODE_ONLY.test(fromFile.title)) return fromFile
  return parseDir(dirs[dirs.length - 1])
}

export interface LogDisplay {
  title: string
  year: number | null
  poster: string | null
  kind: 'movie' | 'tv'
  episode: string
}

/** 卡片 / 记录行标题：TMDB 命中用片名 + 年份 + 海报；未命中时剧集取剧名目录、电影取文件名 */
export function logDisplay(l: MonitorLog, media: Record<string, DedupMediaInfo>): LogDisplay {
  const info = media[mediaKeyOf(l)]
  const episode = logEpisode(l)
  const kind = isTvLog(l, info, episode) ? 'tv' : 'movie'
  if (info?.matched && info.title) return { title: info.title, year: info.year, poster: info.poster_url, kind, episode }
  const parsed =
    kind === 'tv'
      ? seriesTitle(l)
      : [basename(l.file_path), l.file_name].map((s) => parseTitleYear(s)).find((p) => p.title) ?? null
  const fallback = String(l.file_name || basename(l.file_path) || '').trim()
  return { title: parsed?.title || fallback || '未命名文件', year: parsed?.year ?? null, poster: null, kind, episode }
}

// ============ 版本 / 评分 ============

/** 新入库与已有版本的质量标签：只看文件名（目录名里的「4K电影」之类不算） */
export function logVersions(l: MonitorLog): { incoming: QualityTags; existing: QualityTags } {
  return {
    incoming: parseQuality([basename(l.file_path), l.file_name].filter(Boolean).join(' ')),
    existing: parseQuality(basename(l.duplicate_of)),
  }
}

const versionText = (t: QualityTags) => [t.res, t.hdr].filter(Boolean).join(' ')
const DETAIL_KEYS = ['source', 'codec', 'audio'] as const

/**
 * 处理记录里的「旧 → 新」；两边都认不出时不显示。
 * 分辨率与 HDR 相同时改写第一项两边都认得出且不同的片源 / 编码 / 音轨，再没有就写「同为 …」。
 */
export function changeText(v: { incoming: QualityTags; existing: QualityTags }): string {
  const before = versionText(v.existing)
  const after = versionText(v.incoming)
  if (!before && !after) return ''
  if (before !== after) return `${before || '未识别'} → ${after || '未识别'}`
  const key = DETAIL_KEYS.find((k) => v.existing[k] && v.incoming[k] && v.existing[k] !== v.incoming[k])
  return key ? `${before} · ${v.existing[key]} → ${v.incoming[key]}` : `同为 ${before}`
}

/** 显示用的整数分，与重复清理的版本对比一致 */
function displayScore(n: number | null | undefined): number | null {
  if (n == null) return null
  const v = Number(n)
  return Number.isFinite(v) ? Math.round(v) : null
}

/** 分差按显示出来的整数分算，避免「74 分 vs 74 分」却推荐其中一边 */
function scoreDiff(l: MonitorLog): number | null {
  const a = displayScore(l.new_score)
  const b = displayScore(l.existing_score)
  return a == null || b == null ? null : a - b
}

export function formatScore(n: number | null | undefined): string {
  const v = displayScore(n)
  return v == null ? '—' : String(v)
}

export function deltaBadge(l: MonitorLog): { text: string; tone: 'up' | 'down' | 'flat' } | null {
  const d = scoreDiff(l)
  if (d == null) return null
  if (d > 0) return { text: `新版高 ${formatScore(d)} 分`, tone: 'up' }
  if (d < 0) return { text: `新版低 ${formatScore(-d)} 分`, tone: 'down' }
  return { text: '分数相同', tone: 'flat' }
}

/** 评分高的一侧（按钮主次用）；同分或缺分数时不推荐 */
export function preferredSide(l: MonitorLog): 'new' | 'old' | null {
  const d = scoreDiff(l)
  if (!d) return null
  return d > 0 ? 'new' : 'old'
}

// ============ 处理结果 ============

const RESULT: Record<string, { text: string; tone: string }> = {
  detected: { text: '仅通知', tone: '' },
  pending: { text: '待确认', tone: 'run' },
  merged: { text: '已合并', tone: 'ok' },
  kept_new: { text: '保留新版', tone: 'ok' },
  kept_existing: { text: '保留旧版', tone: 'ok' },
  ignored: { text: '已忽略', tone: 'idle' },
}

export function resultBadge(l: MonitorLog): { text: string; tone: string; by: string } {
  const r = RESULT[String(l.result ?? '')] ?? { text: String(l.result ?? '未知'), tone: '' }
  const by = l.decided_by === 'auto' ? '自动' : l.decided_by === 'manual' ? '手动' : ''
  return { ...r, by }
}

// ============ 24 小时分布 / 统计 ============

export interface HourBucket {
  hoursAgo: number
  pending: number
  handled: number
  notified: number
  ignored: number
  total: number
}

const HOUR = 3_600_000

type LogKind = 'pending' | 'handled' | 'notified' | 'ignored'

/** 分布图与统计行共用同一套分类，两处的数字才对得上 */
function logKind(l: MonitorLog): LogKind {
  if (l.result === 'pending') return 'pending'
  if (l.result === 'ignored') return 'ignored'
  if (l.result === 'detected') return 'notified'
  return 'handled'
}

/** 最近 24 小时按小时分桶，下标 0 是 23 小时前、23 是最近一小时；超出窗口或没时间的记录不计 */
export function hourBuckets(logs: MonitorLog[], now = Date.now()): HourBucket[] {
  const buckets = Array.from({ length: 24 }, (_, i) => ({ hoursAgo: 23 - i, pending: 0, handled: 0, notified: 0, ignored: 0, total: 0 }))
  for (const l of logs) {
    const t = logTime(l)
    if (t == null) continue
    const h = Math.max(0, Math.floor((now - t) / HOUR))
    if (h > 23) continue
    const b = buckets[23 - h]
    b[logKind(l)]++
    b.total++
  }
  return buckets
}

export interface MonitorStats {
  duplicates: number
  pending: number
  handled: number
  notified: number
  ignored: number
  /** 24 小时记录超过单次上限，已处理 / 仅通知 / 已忽略只按取到的记录统计 */
  partial: boolean
}

export function monitorStats(day: { items: MonitorLog[]; total: number }, pendingTotal: number): MonitorStats {
  const count = (kind: LogKind) => day.items.filter((l) => logKind(l) === kind).length
  return {
    duplicates: day.total,
    pending: pendingTotal,
    handled: count('handled'),
    notified: count('notified'),
    ignored: count('ignored'),
    partial: day.total > day.items.length,
  }
}
