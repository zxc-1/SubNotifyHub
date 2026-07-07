// features/crawler/sourceMap.ts —— 集中维护 NSFW source 的 canonical id / alias / 展示 label
// 单一来源：canonical id 与数据库/BFF 真实值一致（sehuatang / x1080x / t66y）；
// 旧 UI alias（sht、x1080、1080x）统一在此归一，禁止各组件散落硬编码。

/** 业务/canonical source id，与后端 public.article.source、stats、by_source key 对齐。 */
export const SOURCE_IDS = ['sehuatang', 'x1080x', 't66y'] as const

export type SourceId = (typeof SOURCE_IDS)[number]

/** 旧 alias -> canonical id 映射（键均为小写去空白后的形态）。 */
const ALIAS_TO_CANONICAL: Readonly<Record<string, string>> = {
  sht: 'sehuatang',
  sehuatang: 'sehuatang',
  x1080: 'x1080x',
  '1080x': 'x1080x',
  x1080x: 'x1080x',
  t66y: 't66y',
}

/** canonical id -> 用户可见 label。 */
const CANONICAL_TO_LABEL: Readonly<Record<string, string>> = {
  sehuatang: 'SHT',
  x1080x: 'X1080X',
  t66y: 'T66Y',
}

/** dashboard / stats 默认 DB source，锁定为 canonical，避免旧 alias 漂移。 */
export const DEFAULT_DB_SOURCE = 'sehuatang'

/**
 * 归一化 source：先 strip + lowercase，再按 alias 表映射到 canonical id。
 * 未知 source 返回其小写去空白后的字面值（不臆造 canonical），空值返回空串。
 */
export function canonicalizeSource(raw: string | null | undefined): string {
  const norm = (raw ?? '').trim().toLowerCase()
  if (!norm) return ''
  return ALIAS_TO_CANONICAL[norm] ?? norm
}

/**
 * 用户可见 source label：先 canonical 再取 label；未知 source 回退为原始（canonical 后）值本身，
 * 避免把裸 source id 直接展示给用户。
 */
export function sourceLabel(raw: string | null | undefined): string {
  const canonical = canonicalizeSource(raw)
  if (!canonical) return ''
  return CANONICAL_TO_LABEL[canonical] ?? canonical
}

/**
 * 把 {source: count} 映射为按 label 展示的串，例如 `SHT 5 · X1080X 2`。
 * key 会先 canonical 化，兼容旧 alias key。
 */
export function formatSources(sources: Record<string, number> | null | undefined): string {
  if (!sources) return ''
  const parts: string[] = []
  for (const [key, count] of Object.entries(sources)) {
    parts.push(`${sourceLabel(key)} ${count}`)
  }
  return parts.join(' · ')
}

export interface SourceFilterOption {
  value: string
  label: string
}

/** 海报墙筛选项：value 使用 canonical id，首位为「全部」空 value。 */
export const SOURCE_FILTER_OPTIONS: readonly SourceFilterOption[] = [
  { value: '', label: '全部' },
  ...SOURCE_IDS.map((id) => ({ value: id, label: CANONICAL_TO_LABEL[id] })),
]
