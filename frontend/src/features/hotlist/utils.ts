// features/hotlist/utils.ts —— 规则/标题/格式化的纯函数（脱离 DOM）

import type { AutoRules, Builtin, Snapshot } from './api'

// 纯分页切片：page 从 1 起，page<1 视为第 1 页，越界返回空数组。
export function slicePage<T>(items: T[], page: number, pageSize: number): T[] {
  const p = Math.max(1, Math.floor(page))
  const size = Math.max(1, Math.floor(pageSize))
  const start = (p - 1) * size
  return items.slice(start, start + size)
}


// read_auto_rules 认的全部键（region 后端不读，但旧数据里有，保留以便如实显示）；
// tag_white / tag_black 只能在 Telegram 里改，网页保存时不能丢（strict_meta 是表单里的「详情缺失时拦截」）。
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
  'tag_white',
  'tag_black',
  'strict_meta',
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

// ---------- list meta ----------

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

// ---------- diff helpers (defaults editor) ----------

// 只用于比较：去掉与缺省等价的显式值（block_unrated 缺省放行、strict_meta 缺省拦截，rules.py），
// 关键词按集合比较。保存的数据不经过这里。
function comparableRules(rules: AutoRules): Record<string, unknown> {
  const out = normalizeRules(rules) as Record<string, unknown>
  if (out.block_unrated === false) delete out.block_unrated
  if (out.strict_meta === true) delete out.strict_meta
  for (const k of ['kw_white', 'kw_black', 'tag_white', 'tag_black']) {
    if (Array.isArray(out[k])) out[k] = [...(out[k] as string[])].sort()
  }
  return out
}

export function countRulesDiff(a: AutoRules, b: AutoRules): number {
  const ax = comparableRules(a)
  const bx = comparableRules(b)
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
