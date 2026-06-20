// features/hotlist/utils.ts —— 规则/标题/格式化的纯函数（脱离 DOM）

import type { AutoRules, Builtin, Snapshot, Subscription } from './api'

// 纯分页切片：page 从 1 起，page<1 视为第 1 页，越界返回空数组。
export function slicePage<T>(items: T[], page: number, pageSize: number): T[] {
  const p = Math.max(1, Math.floor(page))
  const size = Math.max(1, Math.floor(pageSize))
  const start = (p - 1) * size
  return items.slice(start, start + size)
}


export const RULE_FIELD_KEYS: ReadonlyArray<keyof AutoRules> = [
  'min_rating',
  'auto_top_n',
  'year_min',
  'year_max',
  'media',
  'region',
  'kw_white',
  'kw_black',
  'block_unrated',
] as const

export function normalizeRules(rules: AutoRules | null | undefined): AutoRules {
  const r = rules && typeof rules === 'object' ? rules : {}
  const out: Record<string, unknown> = {}
  for (const k of RULE_FIELD_KEYS) {
    const v = (r as Record<string, unknown>)[k]
    if (v === null || v === undefined || v === '') continue
    if (Array.isArray(v) && v.length === 0) continue
    out[k] = v
  }
  return out as AutoRules
}

const REGION_LABELS: Record<string, string> = {
  cn: '中国',
  us: '美国',
  kr: '韩国',
  jp: '日本',
  uk: '英国',
}

export function regionLabel(code: string | undefined): string {
  if (!code) return ''
  return REGION_LABELS[code] ?? code
}

export function summarizeRules(rules: AutoRules | null | undefined): string[] {
  const r = normalizeRules(rules)
  const tags: string[] = []
  if (r.min_rating) tags.push(`评分≥${r.min_rating}`)
  if (r.year_min || r.year_max) tags.push(`${r.year_min ?? '—'}-${r.year_max ?? '—'}年`)
  if (r.media === 'movie') tags.push('电影')
  else if (r.media === 'tv') tags.push('剧集')
  if (r.region) tags.push(regionLabel(r.region))
  if (r.kw_white && r.kw_white.length) tags.push(`含 ${r.kw_white.length} 词`)
  if (r.kw_black && r.kw_black.length) tags.push(`排除 ${r.kw_black.length} 词`)
  if (r.auto_top_n) tags.push(`前 ${r.auto_top_n} 条`)
  if (r.block_unrated) tags.push('过滤无评分')
  return tags
}

export function isInheriting(sub: Subscription): boolean {
  const rules = sub?.filters?.auto_rules
  return !rules || Object.keys(rules).length === 0
}

export function countInheriting(subs: Subscription[] | null | undefined): number {
  return (subs ?? []).filter(isInheriting).length
}

// ---------- list meta ----------

interface TypeHint {
  re: RegExp
  type: string
  icon: string
}

const TYPE_HINTS: TypeHint[] = [
  { re: /^movie_/, type: '电影', icon: 'film' },
  { re: /^tv_/, type: '剧集', icon: 'tv' },
  { re: /^show_/, type: '综艺', icon: 'tv' },
  { re: /^book_/, type: '图书', icon: 'book' },
  { re: /^subject_/, type: '综合', icon: 'fire' },
]

export function getListTitle(
  key: string,
  snapshot: Snapshot | null | undefined,
  builtins: Builtin[] | null | undefined,
): string {
  if (!key) return ''
  const fromSnap = snapshot && (snapshot.list_title || snapshot.title)
  if (fromSnap) return String(fromSnap)
  if (Array.isArray(builtins)) {
    const hit = builtins.find((b) => b && b.key === key)
    if (hit && hit.title) return String(hit.title)
  }
  return key
}

export function inferMeta(key: string): { type: string; icon: string } {
  const k = String(key || '')
  for (const h of TYPE_HINTS) {
    if (h.re.test(k)) return { type: h.type, icon: h.icon }
  }
  return { type: '榜单', icon: 'fire' }
}

// ---------- formatting ----------

const pad = (n: number): string => (n < 10 ? `0${n}` : `${n}`)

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

export function ratingClass(score: number | string | null | undefined): string {
  const v = Number(score)
  if (!Number.isFinite(v)) return ''
  if (v >= 8) return 'high'
  if (v >= 6) return 'mid'
  return 'low'
}

export function ratingText(score: number | string | null | undefined): string {
  const v = Number(score)
  if (!Number.isFinite(v)) return '—'
  return v.toFixed(1)
}

// ---------- status derivation ----------

export type SubStatus = 'active' | 'paused' | 'error'

export function deriveStatus(sub: Subscription, snapshot: Snapshot | null | undefined): SubStatus {
  if (sub?.filters?.notify_new_items === false) return 'paused'
  if (snapshot) {
    const lastErr = Number(snapshot.last_error_ts ?? 0)
    const lastOk = Number(snapshot.last_success_ts ?? 0)
    if (lastErr && lastErr > lastOk) return 'error'
  }
  return 'active'
}

// ---------- diff helpers (defaults editor) ----------

export function countRulesDiff(a: AutoRules, b: AutoRules): number {
  const ax = normalizeRules(a) as Record<string, unknown>
  const bx = normalizeRules(b) as Record<string, unknown>
  const keys = new Set<string>([
    ...Object.keys(ax),
    ...Object.keys(bx),
    ...(RULE_FIELD_KEYS as readonly string[]),
  ])
  let n = 0
  for (const k of keys) {
    const av = JSON.stringify(ax[k] ?? null)
    const bv = JSON.stringify(bx[k] ?? null)
    if (av !== bv) n++
  }
  return n
}

// ---------- delivery prefs (browser-local) ----------

const DELIVERY_KEY = 'snh_hotlist_delivery_prefs'

export interface DeliveryPrefs {
  mode: 'incremental' | 'digest'
  sub_policy: 'new_only' | 'paged'
}

export function loadDeliveryPrefs(): DeliveryPrefs {
  try {
    const raw = localStorage.getItem(DELIVERY_KEY)
    if (!raw) return { mode: 'incremental', sub_policy: 'new_only' }
    const v = JSON.parse(raw) as Partial<DeliveryPrefs>
    return {
      mode: v.mode === 'digest' ? 'digest' : 'incremental',
      sub_policy: v.sub_policy === 'paged' ? 'paged' : 'new_only',
    }
  } catch {
    return { mode: 'incremental', sub_policy: 'new_only' }
  }
}

export function saveDeliveryPrefs(prefs: DeliveryPrefs): void {
  try {
    localStorage.setItem(DELIVERY_KEY, JSON.stringify(prefs))
  } catch {
    /* quota / private mode */
  }
}
