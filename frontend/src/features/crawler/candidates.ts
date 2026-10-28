// features/crawler/candidates.ts —— 同番号投递候选（原先在 PosterDetailModal / PosterMetaList 各存一份，合并到这里）
// 身份是 article id，不是标题：同标题的不同帖子各自独立可投。
// 当前条目与 rank 列表合并时，rank 行缺磁力不能抹掉当前条目已有的磁力（旧版 BFF 会漏）。

import type { PosterDetail } from './api'
import { rankReasonsText } from './utils'

export interface DeliveryCandidate {
  article_id?: string | number
  item_id?: string | number
  title?: string
  magnet?: string
  score?: number
  reasons?: string[]
}

export function candidateKey(candidate: DeliveryCandidate): string {
  return String(candidate.article_id ?? candidate.item_id ?? '').trim()
}

export function candidateHasMagnet(candidate: DeliveryCandidate | null | undefined): boolean {
  return Boolean(String(candidate?.magnet ?? '').trim())
}

export function deliveryCandidates(detail: PosterDetail | null): DeliveryCandidate[] {
  if (!detail) return []
  const byId = new Map<string, DeliveryCandidate>()
  const ownId = String(detail.id ?? '').trim()
  if (ownId) {
    byId.set(ownId, {
      article_id: ownId,
      title: String(detail.title ?? ''),
      magnet: typeof detail.magnet === 'string' ? detail.magnet : '',
    })
  }
  const ranked = Array.isArray(detail.rank?.candidates) ? detail.rank.candidates : []
  for (const raw of ranked) {
    const candidate = raw as DeliveryCandidate
    const id = candidateKey(candidate)
    if (!id) continue
    const previous = byId.get(id)
    const merged = { ...(previous ?? {}), ...candidate, article_id: id }
    if (!candidateHasMagnet(candidate) && candidateHasMagnet(previous)) merged.magnet = previous?.magnet
    byId.set(id, merged)
  }
  return [...byId.values()]
}

/** 默认投递对象：rank 推荐的最佳候选（须有磁力），否则第一个有磁力的；都没有返回空串。 */
export function defaultDeliveryCandidateId(detail: PosterDetail | null): string {
  const candidates = deliveryCandidates(detail)
  if (!candidates.length) return ''
  const bestId = String(detail?.rank?.bestArticleId ?? '').trim()
  const best = candidates.find((c) => candidateKey(c) === bestId && candidateHasMagnet(c))
  if (best) return candidateKey(best)
  const firstAvailable = candidates.find(candidateHasMagnet)
  return firstAvailable ? candidateKey(firstAvailable) : ''
}

const SHORT_REASON: Readonly<Record<string, string>> = {
  '4k': '4K',
  '1080p': '1080P',
  '720p': '720P',
  subtitle: '中字',
  uncensored: '无码',
}

/** 版本按钮上的短标签（「4K · 中字」）；没有可识别的画质 / 字幕标记时返回空串。 */
export function versionShortLabel(candidate: DeliveryCandidate | null | undefined): string {
  const reasons = Array.isArray(candidate?.reasons) ? candidate.reasons : []
  return reasons
    .map((r) => SHORT_REASON[String(r).trim().toLowerCase()])
    .filter(Boolean)
    .join(' · ')
}

/** 版本列表的说明行：评分理由中文化；没磁力时补「缺磁力」（rank 已标注的不重复）。 */
export function versionReasonText(candidate: DeliveryCandidate): string {
  const reasons = Array.isArray(candidate.reasons) ? candidate.reasons : []
  const text = reasons.length ? rankReasonsText(reasons) : ''
  if (candidateHasMagnet(candidate) || reasons.includes('missing_magnet')) return text || '基础候选'
  return text ? `${text} · 缺磁力` : '缺磁力'
}
