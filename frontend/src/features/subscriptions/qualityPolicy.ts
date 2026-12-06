// features/subscriptions/qualityPolicy.ts —— 订阅质量策略的标签口径和编辑规则
// 标签识别照后端 domain/media_workflows/policies.py 的 technical_exclusion：大小写、空格、点、横线不影响，
// 4K 是 2160p，DV / DoVi 是杜比视界，H.265 / x265 是 HEVC。排除项（excluded_keywords）里认得出的是技术标签，
// 其余是普通关键词；优先顺序（legacy_scoring.*_priority）只能放同一类、不重复的标签。
import type { LegacyQualityScoring } from '@/types/media'

export type QualityComponent = 'resolution' | 'hdr' | 'video_codec'
export type QualityTag = ['resolution', number] | ['hdr', string] | ['video_codec', string]

const HDR_ALIASES: Record<string, string> = {
  dolbyvision: 'dolby_vision',
  dovi: 'dolby_vision',
  dv: 'dolby_vision',
  'hdr10+': 'hdr10_plus',
  hdr10plus: 'hdr10_plus',
  hdrvivid: 'hdr_vivid',
  hdr10: 'hdr10',
  hdr: 'hdr',
  sdr: 'sdr',
}
const CODEC_ALIASES: Record<string, string> = {
  avc: 'avc',
  h264: 'avc',
  x264: 'avc',
  hevc: 'hevc',
  h265: 'hevc',
  x265: 'hevc',
  av1: 'av1',
  vp9: 'vp9',
}
const HDR_LABELS: Record<string, string> = {
  dolby_vision: 'Dolby Vision',
  hdr10_plus: 'HDR10+',
  hdr_vivid: 'HDR Vivid',
  hdr10: 'HDR10',
  hdr: 'HDR',
  sdr: 'SDR',
}
const CODEC_LABELS: Record<string, string> = { hevc: 'HEVC', avc: 'AVC', av1: 'AV1', vp9: 'VP9' }

/** 默认顺序（得分从高到低，同后端 _legacy_score 的默认分） */
export const DEFAULT_ORDER: Record<QualityComponent, string[]> = {
  resolution: ['2160p', '1080p', '720p', '480p'],
  hdr: ['Dolby Vision', 'HDR10+', 'HDR Vivid', 'HDR10', 'HDR'],
  video_codec: ['HEVC', 'AVC', 'AV1', 'VP9'],
}

/** 排除项里可以直接点的技术标签 */
export const EXCLUDABLE: Record<QualityComponent, string[]> = {
  resolution: ['2160p', '1080p', '720p', '480p'],
  hdr: ['SDR', 'HDR', 'HDR10', 'HDR10+', 'HDR Vivid', 'Dolby Vision'],
  video_codec: ['AVC', 'HEVC', 'AV1', 'VP9'],
}

export type ScoringFactor = 'resolution' | 'hdr' | 'codec' | 'source' | 'audio' | 'file_size'

export const SCORING_FACTORS: Array<{ key: ScoringFactor; label: string }> = [
  { key: 'resolution', label: '分辨率' },
  { key: 'hdr', label: 'HDR' },
  { key: 'codec', label: '编码' },
  { key: 'source', label: '片源' },
  { key: 'audio', label: '音轨' },
  { key: 'file_size', label: '文件大小' },
]

export const DEFAULT_FACTORS: Record<ScoringFactor, boolean> = {
  resolution: true,
  hdr: true,
  codec: true,
  source: true,
  audio: true,
  file_size: true,
}

function resolutionHeight(value: string): number | null {
  const v = value.trim().toLowerCase()
  if (v === '4k') return 2160
  if (v === '8k') return 4320
  const match = /^([1-9][0-9]{1,3})p$/.exec(v)
  return match ? Number(match[1]) : null
}

export function qualityTag(label: string): QualityTag | null {
  const height = resolutionHeight(label)
  if (height !== null) return ['resolution', height]
  const key = label
    .trim()
    .toLowerCase()
    .replace(/[ ._-]+/g, '')
  if (key in HDR_ALIASES) return ['hdr', HDR_ALIASES[key]]
  if (key in CODEC_ALIASES) return ['video_codec', CODEC_ALIASES[key]]
  return null
}

function sameTag(a: QualityTag | null, b: QualityTag | null): boolean {
  return a !== null && b !== null && a[0] === b[0] && a[1] === b[1]
}

/** 标签的规范写法：2160p、Dolby Vision、HEVC */
export function canonicalLabel(tag: QualityTag): string {
  if (tag[0] === 'resolution') return `${tag[1]}p`
  if (tag[0] === 'hdr') return HDR_LABELS[tag[1]] ?? tag[1]
  return CODEC_LABELS[tag[1]] ?? tag[1]
}

/** 排除项（后端没给时当空表）*/
type Keywords = readonly string[] | undefined

/** 排除项分成技术标签（规范写法、去重）和普通关键词 */
export function splitExclusions(keywords: Keywords): {
  labels: string[]
  keywords: string[]
} {
  const labels: string[] = []
  const plain: string[] = []
  for (const keyword of keywords ?? []) {
    const tag = qualityTag(keyword)
    if (!tag) plain.push(keyword)
    else if (!labels.includes(canonicalLabel(tag))) labels.push(canonicalLabel(tag))
  }
  return { labels, keywords: plain }
}

export function isExcluded(keywords: Keywords, label: string): boolean {
  const tag = qualityTag(label)
  return (keywords ?? []).some((k) => sameTag(qualityTag(k), tag))
}

/** 点一个技术标签：已排除就把它和它的别名一起去掉，没排除就加上规范写法 */
export function toggleExclusion(keywords: Keywords, label: string): string[] {
  const tag = qualityTag(label)
  const current = keywords ?? []
  if (isExcluded(current, label)) return current.filter((k) => !sameTag(qualityTag(k), tag))
  return [...current, label]
}

/** 换普通关键词，技术标签保持原写法和原顺序 */
export function replaceKeywords(keywords: Keywords, plain: readonly string[]): string[] {
  return [...(keywords ?? []).filter((k) => qualityTag(k) !== null), ...plain]
}

export interface PriorityItem {
  label: string
  enabled: boolean
}

/**
 * 某一类的优先顺序：已有的按原顺序、换成规范写法并去重，打开；没列到的按默认顺序关着补在后面。
 * 没列到的标签后端只给低分，所以不能在保存时悄悄补进顺序。还没开评分（undefined）时按默认顺序全开。
 */
export function priorityItems(
  existing: readonly string[] | undefined,
  component: QualityComponent,
): PriorityItem[] {
  if (existing === undefined)
    return DEFAULT_ORDER[component].map((label) => ({ label, enabled: true }))
  const labels: string[] = []
  for (const value of existing) {
    const tag = qualityTag(value)
    if (tag && tag[0] === component && !labels.includes(canonicalLabel(tag))) {
      labels.push(canonicalLabel(tag))
    }
  }
  const missing = DEFAULT_ORDER[component].filter((label) => !labels.includes(label))
  return [
    ...labels.map((label) => ({ label, enabled: true })),
    ...missing.map((label) => ({ label, enabled: false })),
  ]
}

/** 后端规则：评分开关是空字典时全开；给了字典就只认写成 true 的。保存时六个都显式写上 */
export function fullFactors(
  factors: LegacyQualityScoring['scoring_factors'] | undefined,
): Record<ScoringFactor, boolean> {
  if (!factors || Object.keys(factors).length === 0) return { ...DEFAULT_FACTORS }
  const raw = factors as Partial<Record<ScoringFactor, boolean>>
  return Object.fromEntries(SCORING_FACTORS.map(({ key }) => [key, raw[key] === true])) as Record<
    ScoringFactor,
    boolean
  >
}

const RANK_LABELS: Array<[key: string, label: string]> = [
  ['resolution', '分辨率'],
  ['hdr', 'HDR 偏好'],
  ['video_codec', '编码偏好'],
  ['release_source', '片源'],
  ['audio_codec', '音轨'],
  ['legacy_score', '综合分'],
]

/** 搜索预览里候选的评分分量（evaluate_quality 的 rank_components），只读显示，前端不自己算分 */
export function rankComponents(
  components: Record<string, number | null | undefined>,
): Array<{ key: string; label: string; value: string }> {
  return RANK_LABELS.filter(([key]) => typeof components[key] === 'number').map(([key, label]) => {
    const value = components[key] as number
    return {
      key,
      label,
      value: key === 'resolution' ? `${value}p` : String(Number(value.toFixed(2))),
    }
  })
}
