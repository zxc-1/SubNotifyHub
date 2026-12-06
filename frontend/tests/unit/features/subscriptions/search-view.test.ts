import { describe, expect, it } from 'vitest'
import {
  candidateView,
  decisionCounts,
  episodesText,
  sourceOutcomeView,
  summaryHeadline,
  summaryNotes,
} from '@/features/subscriptions/searchView'
import {
  makeCandidate,
  makeSearchSummary,
  makeSourceOutcome,
} from '../../../fixtures/media/subscriptions'

describe('搜索预览：每个来源的结果', () => {
  it('写来源名、状态、结果数、请求和页数；截断、频道出错另写', () => {
    const view = sourceOutcomeView(
      makeSourceOutcome({
        source_id: 'tg_public',
        status: 'partial',
        hits_count: 12,
        requests: 4,
        pages: 2,
        truncated: true,
        error_code: 'SEARCH_HIT_BUDGET_EXCEEDED',
        channel_errors: { 频道A: 'UPSTREAM_ERROR', 频道B: 'UPSTREAM_ERROR' },
      }),
    )
    expect(view.source).toBe('TG 公开频道')
    expect(view.status).toEqual({ label: '没搜完', tone: 'warning' })
    expect(view.hits).toBe(12)
    expect(view.reason).toBe('结果太多，只取了一部分')
    expect(view.notes).toEqual(['4 次请求 · 2 页', '只取了一部分结果', '2 个频道出错'])
  })

  it('没配置、要登录的写原因；登录入口只认 http(s) 地址', () => {
    const view = sourceOutcomeView(
      makeSourceOutcome({
        source_id: 're0',
        status: 'not_configured',
        hits_count: 0,
        requests: 0,
        pages: 0,
        error_code: 'SEARCH_AUTH_REQUIRED',
        user_entry_url: 'https://re0.me/login',
      }),
    )
    expect(view.status.label).toBe('没配置')
    expect(view.reason).toBe('要先登录')
    expect(view.notes).toEqual([])
    expect(view.entryUrl).toBe('https://re0.me/login')
    expect(
      sourceOutcomeView(makeSourceOutcome({ user_entry_url: 'javascript:alert(1)' })).entryUrl,
    ).toBeNull()
    expect(sourceOutcomeView(makeSourceOutcome({ status: 'failed' })).status.tone).toBe('danger')
  })
})

describe('搜索预览：整体状态', () => {
  it('没跑完写搜索中；失败、没来源、没搜全、搜完分别写', () => {
    expect(summaryHeadline(makeSearchSummary({ complete: false, job_state: 'running' }))).toEqual({
      label: '搜索中',
      tone: 'info',
    })
    expect(summaryHeadline(makeSearchSummary({ search_status: 'failed' })).tone).toBe('danger')
    expect(summaryHeadline(makeSearchSummary({ search_status: 'not_configured' })).label).toBe(
      '没有可用的搜索来源',
    )
    expect(summaryHeadline(makeSearchSummary({ selection_status: 'failed' })).label).toBe(
      '挑选候选时出错',
    )
    expect(summaryHeadline(makeSearchSummary({ search_status: 'partial' })).label).toBe(
      '搜完了，有些没搜全',
    )
    expect(summaryHeadline(makeSearchSummary({ truncated: true })).tone).toBe('warning')
    expect(summaryHeadline(makeSearchSummary())).toEqual({ label: '搜完了', tone: 'success' })
  })

  it('补充说明：只保留了一部分候选、没来得及验链、允许秒传', () => {
    expect(
      summaryNotes(
        makeSearchSummary({
          truncated: true,
          enable_rapid: true,
          counts: { hits: 300, candidates: 200, validation_unchecked: 7 },
        }),
      ),
    ).toEqual(['结果太多，只保留了 200 个候选', '7 个候选没来得及验链', '允许跨网盘秒传'])
    expect(summaryNotes(makeSearchSummary())).toEqual([])
  })

  it('按决定数候选，顺序固定：采用、待确认、不用、不可用', () => {
    expect(
      decisionCounts(makeSearchSummary({ counts: { accepted: 2, rejected: 5, unavailable: 1 } })),
    ).toEqual([
      { decision: 'accepted', label: '采用', count: 2 },
      { decision: 'review', label: '待确认', count: 0 },
      { decision: 'rejected', label: '不用', count: 5 },
      { decision: 'unavailable', label: '不可用', count: 1 },
    ])
  })
})

describe('搜索预览：候选', () => {
  it('115 分享：决定、片名、集、质量标签、怎么拿、从哪来、评分分量', () => {
    const view = candidateView(makeCandidate())
    expect(view.decision).toEqual({ label: '采用', tone: 'success' })
    expect(view.reason).toBeNull()
    expect(view.title).toBe('Breaking.Bad.S01.1080p.BluRay')
    expect(view.year).toBe(2008)
    expect(view.episodes).toBe('S01E01')
    expect(view.quality).toEqual(['1080p', 'HEVC'])
    expect(view.kind).toBe('115 分享')
    expect(view.mode).toBe('115 转存')
    expect(view.source).toBe('盘搜')
    expect(view.verification).toBeNull()
    expect(view.rank.map((r) => `${r.label} ${r.value}`)).toEqual([
      '分辨率 1080p',
      '编码偏好 2',
      '片源 3',
    ])
  })

  it('不用的写原因和质量原因；要解锁的写约多少积分；磁力写离线下载、下载后核验；多个出处写数量', () => {
    const rejected = candidateView(
      makeCandidate({
        decision: 'rejected',
        reason_code: 'QUALITY_RESOLUTION_BELOW_MINIMUM',
        quality_decision: {
          allowed: false,
          policy_revision: 3,
          reason_codes: ['QUALITY_RESOLUTION_BELOW_MINIMUM', 'QUALITY_EXCLUDED_KEYWORD'],
          rank_components: { resolution: 720 },
        },
      }),
    )
    expect(rejected.reason).toBe('分辨率低于下限')
    // 不用的原因就是第一个质量原因（search/selector.py），质量那行只写另外的，不重复
    expect(rejected.qualityReasons).toEqual(['命中排除项'])
    const onlyOne = candidateView(
      makeCandidate({
        decision: 'review',
        reason_code: 'QUALITY_RESOLUTION_UNKNOWN',
        quality_decision: {
          allowed: false,
          policy_revision: 3,
          reason_codes: ['QUALITY_RESOLUTION_UNKNOWN'],
          rank_components: {},
        },
      }),
    )
    expect(onlyOne.reason).toBe('看不出分辨率')
    expect(onlyOne.qualityReasons).toEqual([])

    const locked = candidateView(
      makeCandidate({
        decision: 'review',
        reason_code: 'RESOURCE_ACCESS_REQUIRED',
        access_state: 'locked',
        estimated_unlock_cost: 5,
        provider_id: 'quark',
        acquisition_mode: null,
      }),
    )
    expect(locked.reason).toBe('要解锁或登录才能用')
    expect(locked.access).toBe('要解锁，约 5 积分')
    expect(locked.kind).toBe('夸克 分享')
    expect(locked.mode).toBeNull()

    const magnet = candidateView(
      makeCandidate({
        resource_kind: 'magnet',
        provider_id: null,
        acquisition_mode: 'pan115_offline',
        verification_stage: 'post_download',
        provenance: [
          { ...makeCandidate().provenance[0], source_id: 'tg_public' },
          { ...makeCandidate().provenance[0], source_id: 'pansou' },
          { ...makeCandidate().provenance[0], source_id: 'pansou' },
        ],
        source_hint: 'tg_public',
      }),
    )
    expect(magnet.kind).toBe('磁力')
    expect(magnet.mode).toBe('115 离线下载')
    expect(magnet.verification).toBe('下载后核验')
    expect(magnet.source).toBe('TG 公开频道 等 3 处')
    expect(candidateView(makeCandidate({ verification_stage: 'pre_transfer' })).verification).toBe(
      '转存前验链',
    )
  })

  it('集号按季合并成段；电影和没写集的不写', () => {
    const ep = (season: number, episode: number) => ({
      tmdb_id: 1396,
      media_type: 'tv',
      season,
      episode,
    })
    expect(episodesText([ep(1, 3), ep(1, 1), ep(1, 2), ep(1, 5), ep(2, 1)])).toBe(
      'S01E01–E03、E05 · S02E01',
    )
    expect(
      episodesText([{ tmdb_id: 438631, media_type: 'movie', season: 0, episode: 0 }]),
    ).toBeNull()
    expect(episodesText([])).toBeNull()
  })
})
