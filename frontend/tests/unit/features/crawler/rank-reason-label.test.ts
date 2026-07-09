// tests/unit/features/crawler/rank-reason-label.test.ts — rank 评分码 → 中文文案映射
// 后端 candidate_ranker 吐的是裸码（4k/1080p/subtitle/size/emby/...），前端展示需中文化，不漏裸码。

import { describe, expect, it } from 'vitest'
import { rankReasonsText } from '@/features/crawler/utils'

describe('rankReasonsText', () => {
  it('maps known quality codes to Chinese labels', () => {
    expect(rankReasonsText(['4k'])).toBe('4K 画质')
    expect(rankReasonsText(['1080p'])).toBe('1080P 高清')
    expect(rankReasonsText(['720p'])).toBe('720P')
    expect(rankReasonsText(['subtitle'])).toBe('中文字幕')
    expect(rankReasonsText(['uncensored'])).toBe('无码')
    expect(rankReasonsText(['size'])).toBe('体积占优')
    expect(rankReasonsText(['emby'])).toBe('已入库')
    expect(rankReasonsText(['missing_magnet'])).toBe('缺磁力')
  })

  it('joins multiple reasons with a separator', () => {
    expect(rankReasonsText(['subtitle', '1080p'])).toBe('中文字幕 · 1080P 高清')
  })

  it('maps delivery_status:<code> to a friendly label', () => {
    expect(rankReasonsText(['delivery_status:delivered'])).toBe('已投递')
    expect(rankReasonsText(['delivery_status:queued'])).toBe('投递中')
    expect(rankReasonsText(['delivery_status:failed'])).toBe('投递失败')
  })

  it('falls back to 基础候选 when reasons is empty or not an array', () => {
    expect(rankReasonsText([])).toBe('基础候选')
    expect(rankReasonsText(undefined)).toBe('基础候选')
    expect(rankReasonsText('nope' as unknown as string[])).toBe('基础候选')
  })

  it('keeps unknown codes verbatim rather than dropping them', () => {
    expect(rankReasonsText(['subtitle', 'mystery'])).toBe('中文字幕 · mystery')
  })
})
