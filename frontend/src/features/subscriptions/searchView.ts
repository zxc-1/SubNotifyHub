// features/subscriptions/searchView.ts —— 搜索预览的展示规则（设计 6.2）
// 后端：services/media_workflows/search/results.py（source_outcome_view、candidate_view、freeze_result）、
// selector.py（决定和原因）、domain/media_workflows/policies.py（rank_components）。
// 只读展示：分数、排序都按后端给的，前端不自己算；预览不转存、不解锁。
import { providerLabel } from '@/api/media/directories'
import type { SearchCandidate, SearchSourceOutcome, SearchSummary } from '@/types/media'
import { canonicalLabel, qualityTag, rankComponents } from './qualityPolicy'
import { candidateDecision, reasonText, searchSourceLabel, type Labeled } from './subscriptionView'

export interface SourceOutcomeView {
  source: string
  status: Labeled
  hits: number
  reason: string | null
  notes: string[]
  retryAt: string | null
  /** 来源给的用户入口（例如要去网页登录）；只认 http(s) */
  entryUrl: string | null
}

const OUTCOME_STATUS: Record<SearchSourceOutcome['status'], Labeled> = {
  success: { label: '完成', tone: 'success' },
  partial: { label: '没搜完', tone: 'warning' },
  failed: { label: '失败', tone: 'danger' },
  skipped: { label: '跳过', tone: 'neutral' },
  not_configured: { label: '没配置', tone: 'neutral' },
  unsupported: { label: '不支持', tone: 'neutral' },
}

function safeUrl(value: string | null | undefined): string | null {
  if (!value) return null
  try {
    const url = new URL(value)
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null
  } catch {
    return null
  }
}

export function sourceOutcomeView(outcome: SearchSourceOutcome): SourceOutcomeView {
  const notes: string[] = []
  if (outcome.requests > 0 || outcome.pages > 0) {
    notes.push(`${outcome.requests} 次请求 · ${outcome.pages} 页`)
  }
  if (outcome.truncated) notes.push('只取了一部分结果')
  const channelErrors = Object.keys(outcome.channel_errors ?? {}).length
  if (channelErrors > 0) notes.push(`${channelErrors} 个频道出错`)
  return {
    source: searchSourceLabel(outcome.source_id),
    status: OUTCOME_STATUS[outcome.status] ?? { label: outcome.status, tone: 'neutral' },
    hits: outcome.hits_count,
    reason: reasonText(outcome.error_code),
    notes,
    retryAt: outcome.retry_at ?? null,
    entryUrl: safeUrl(outcome.user_entry_url),
  }
}

export function summaryHeadline(summary: SearchSummary): Labeled {
  if (!summary.complete) return { label: '搜索中', tone: 'info' }
  if (summary.search_status === 'failed') return { label: '搜索失败', tone: 'danger' }
  if (summary.search_status === 'not_configured')
    return { label: '没有可用的搜索来源', tone: 'warning' }
  if (summary.search_status === 'unsupported')
    return { label: '用到的来源都不支持搜索', tone: 'warning' }
  if (summary.selection_status === 'failed') return { label: '挑选候选时出错', tone: 'danger' }
  if (
    summary.search_status === 'partial' ||
    summary.selection_status !== 'complete' ||
    summary.truncated
  ) {
    return { label: '搜完了，有些没搜全', tone: 'warning' }
  }
  return { label: '搜完了', tone: 'success' }
}

export function summaryNotes(summary: SearchSummary): string[] {
  const counts = summary.counts ?? {}
  const notes: string[] = []
  if (summary.truncated && typeof counts.candidates === 'number') {
    notes.push(`结果太多，只保留了 ${counts.candidates} 个候选`)
  }
  if ((counts.validation_unchecked ?? 0) > 0) {
    notes.push(`${counts.validation_unchecked} 个候选没来得及验链`)
  }
  if (summary.enable_rapid) notes.push('允许跨网盘秒传')
  return notes
}

const DECISION_ORDER: SearchCandidate['decision'][] = [
  'accepted',
  'review',
  'rejected',
  'unavailable',
]

export function decisionCounts(
  summary: SearchSummary,
): Array<{ decision: SearchCandidate['decision']; label: string; count: number }> {
  const counts = summary.counts ?? {}
  return DECISION_ORDER.map((decision) => ({
    decision,
    label: candidateDecision(decision).label,
    count: counts[decision] ?? 0,
  }))
}

type Episode = SearchCandidate['media']['episodes'][number]

const pad = (n: number) => String(n).padStart(2, '0')

/** 集号按季合并成段：S01E01–E03、E05 · S02E01；电影、没写集的返回 null */
export function episodesText(episodes: readonly Episode[]): string | null {
  const bySeason = new Map<number, number[]>()
  for (const ep of episodes) {
    if (ep.media_type !== 'tv') continue
    const list = bySeason.get(ep.season) ?? []
    list.push(ep.episode)
    bySeason.set(ep.season, list)
  }
  if (bySeason.size === 0) return null
  return [...bySeason.entries()]
    .sort(([a], [b]) => a - b)
    .map(([season, list]) => {
      const sorted = [...new Set(list)].sort((a, b) => a - b)
      const runs: string[] = []
      let start = sorted[0]
      let prev = sorted[0]
      for (const ep of [...sorted.slice(1), Number.NaN]) {
        if (ep === prev + 1) {
          prev = ep
          continue
        }
        runs.push(start === prev ? `E${pad(start)}` : `E${pad(start)}–E${pad(prev)}`)
        start = ep
        prev = ep
      }
      return `S${pad(season)}${runs.join('、')}`
    })
    .join(' · ')
}

const MODES: Record<string, string> = {
  pan115_receive: '115 转存',
  native_receive: '同网盘转存',
  rapid: '跨网盘秒传',
  pan115_offline: '115 离线下载',
}

const VERIFICATION: Record<string, string> = {
  pre_transfer: '转存前验链',
  post_download: '下载后核验',
}

export interface CandidateView {
  decision: Labeled
  reason: string | null
  title: string
  year: number | null
  episodes: string | null
  quality: string[]
  kind: string
  mode: string | null
  access: string | null
  source: string | null
  verification: string | null
  rank: Array<{ key: string; label: string; value: string }>
  qualityReasons: string[]
}

function kindText(candidate: SearchCandidate): string {
  if (candidate.resource_kind === 'magnet') return '磁力'
  if (candidate.resource_kind === 'share') {
    return candidate.provider_id ? `${providerLabel(candidate.provider_id)} 分享` : '分享'
  }
  return '看不出类型'
}

function accessText(candidate: SearchCandidate): string | null {
  if (candidate.access_state === 'locked') {
    const cost = candidate.estimated_unlock_cost
    return typeof cost === 'number' ? `要解锁，约 ${cost} 积分` : '要解锁'
  }
  if (candidate.access_state === 'unsupported') return '打不开'
  return null
}

function sourceText(candidate: SearchCandidate): string | null {
  const first = candidate.source_hint ?? candidate.provenance[0]?.source_id ?? null
  if (!first) return null
  const label = searchSourceLabel(first)
  const count = candidate.provenance.length
  return count > 1 ? `${label} 等 ${count} 处` : label
}

function qualityText(quality: Record<string, string>): string[] {
  return ['resolution', 'hdr', 'video_codec']
    .map((key) => quality[key])
    .filter((value): value is string => typeof value === 'string' && value !== '')
    .map((value) => {
      const tag = qualityTag(value)
      return tag ? canonicalLabel(tag) : value
    })
}

export function candidateView(candidate: SearchCandidate): CandidateView {
  const quality = candidate.quality_decision
  return {
    decision: candidateDecision(candidate.decision),
    reason: reasonText(candidate.reason_code),
    title: candidate.media.title,
    year: candidate.media.year ?? null,
    episodes: episodesText(candidate.media.episodes),
    quality: qualityText(candidate.media.quality ?? {}),
    kind: kindText(candidate),
    mode: candidate.acquisition_mode ? (MODES[candidate.acquisition_mode] ?? null) : null,
    access: accessText(candidate),
    source: sourceText(candidate),
    verification: candidate.verification_stage
      ? (VERIFICATION[candidate.verification_stage] ?? null)
      : null,
    rank: rankComponents(quality.rank_components ?? {}),
    // 质量不过时，不用 / 待确认的原因就是第一个质量原因（search/selector.py）：这里只写另外的，不重复
    qualityReasons: (quality.reason_codes ?? [])
      .filter((code) => code !== candidate.reason_code)
      .map((code) => reasonText(code) ?? code),
  }
}
