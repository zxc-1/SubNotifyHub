import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import {
  makeCandidate,
  makeSearchSummary,
  makeSourceOutcome,
  makeSubscription,
} from '../../../fixtures/media/subscriptions'

const api = { searchSummary: vi.fn(), candidates: vi.fn() }
vi.mock('@/features/subscriptions/api', () => ({ useSubscriptionsApi: () => api }))

const { default: SearchPreview } =
  await import('@/features/subscriptions/components/SearchPreview.vue')
const { ApiError } = await import('@/api/errors')

const NOW = Date.parse('2026-12-04T12:00:00Z')
const accepted = makeCandidate()
const rejected = makeCandidate({
  candidate_id: 'cand_2',
  decision: 'rejected',
  reason_code: 'MEDIA_TITLE_MISMATCH',
  media: { title: 'Better.Call.Saul.S01', year: 2015, episodes: [], quality: {} },
})

function mountPreview(props: Record<string, unknown> = {}) {
  return mount(SearchPreview, {
    props: {
      sub: makeSubscription(),
      jobId: 'job_s',
      reloadKey: 0,
      readOnly: false,
      starting: false,
      now: NOW,
      ...props,
    },
  })
}

describe('搜索预览', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.searchSummary.mockReset()
    api.candidates.mockReset()
    api.searchSummary.mockResolvedValue(
      makeSearchSummary({ counts: { hits: 5, candidates: 2, accepted: 1, rejected: 1 } }),
    )
    api.candidates.mockResolvedValue({ items: [accepted, rejected], next_cursor: 'c2', total: 2 })
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('还没搜过：说明只搜不转存、不解锁，「开始搜索预览」交给页面；只读时点不了', async () => {
    const w = mountPreview({ jobId: null })
    await flushPromises()
    expect(w.text()).toContain('只搜不转存')
    expect(w.text()).toContain('不解锁')
    expect(api.searchSummary).not.toHaveBeenCalled()
    await w.find('[data-action="start-search"]').trigger('click')
    expect(w.emitted('start')).toHaveLength(1)
    await w.setProps({ readOnly: true })
    expect(w.find('[data-action="start-search"]').attributes('disabled')).toBeDefined()
    await w.setProps({ readOnly: false, starting: true })
    expect(w.find('[data-action="start-search"]').attributes('disabled')).toBeDefined()
  })

  it('没跑完写搜索中，每 3 秒重读一次；跑完后写整体结果、各来源结果，再读候选', async () => {
    vi.useFakeTimers()
    api.searchSummary
      .mockResolvedValueOnce(
        makeSearchSummary({ complete: false, job_state: 'running', source_outcomes: [] }),
      )
      .mockResolvedValue(
        makeSearchSummary({
          counts: { hits: 5, candidates: 2, accepted: 1, rejected: 1 },
          effective_sources: ['pansou', 're0'],
          source_outcomes: [
            makeSourceOutcome(),
            makeSourceOutcome({
              source_id: 're0',
              status: 'not_configured',
              hits_count: 0,
              requests: 0,
              pages: 0,
              error_code: 'SEARCH_AUTH_REQUIRED',
              user_entry_url: 'https://re0.me/login',
              retry_at: '2026-12-04T12:05:00Z',
            }),
          ],
        }),
      )
    const w = mountPreview()
    await flushPromises()
    expect(api.searchSummary).toHaveBeenCalledWith('job_s', expect.any(AbortSignal))
    expect(w.find('[data-test="headline"]').text()).toBe('搜索中')
    expect(api.candidates).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(3000)
    await flushPromises()
    expect(api.searchSummary).toHaveBeenCalledTimes(2)
    expect(w.find('[data-test="headline"]').text()).toBe('搜完了')
    expect(w.text()).toContain('结果保留到')
    expect(w.find('[data-test="effective"]').text()).toContain('盘搜、HDHive')
    const pansou = w.find('[data-outcome="pansou"]')
    expect(pansou.text()).toContain('盘搜')
    expect(pansou.text()).toContain('完成')
    expect(pansou.text()).toContain('3 个结果')
    const re0 = w.find('[data-outcome="re0"]')
    expect(re0.text()).toContain('没配置')
    expect(re0.text()).toContain('要先登录')
    expect(re0.text()).toContain('5 分钟后可以再试')
    const entry = re0.find('a[data-test="entry"]')
    expect(entry.attributes('href')).toBe('https://re0.me/login')
    expect(entry.attributes('rel')).toContain('noreferrer')
    expect(api.candidates).toHaveBeenCalledWith(
      'job_s',
      { limit: 50, cursor: null },
      expect.any(AbortSignal),
    )
    // 跑完就不再重读
    await vi.advanceTimersByTimeAsync(9000)
    expect(api.searchSummary).toHaveBeenCalledTimes(2)
  })

  it('离开页面就不再重读', async () => {
    vi.useFakeTimers()
    api.searchSummary.mockResolvedValue(
      makeSearchSummary({ complete: false, job_state: 'running', source_outcomes: [] }),
    )
    const w = mountPreview()
    await flushPromises()
    w.unmount()
    await vi.advanceTimersByTimeAsync(9000)
    expect(api.searchSummary).toHaveBeenCalledTimes(1)
  })

  it('候选写决定、原因、片名、集、质量、怎么拿、评分分量；按决定筛选从头读；加载更多', async () => {
    const w = mountPreview()
    await flushPromises()
    const first = w.find('[data-candidate="cand_1"]')
    expect(first.text()).toContain('采用')
    expect(first.text()).toContain('Breaking.Bad.S01.1080p.BluRay')
    expect(first.text()).toContain('S01E01')
    expect(first.text()).toContain('1080p')
    expect(first.text()).toContain('HEVC')
    expect(first.text()).toContain('115 分享')
    expect(first.text()).toContain('115 转存')
    expect(first.text()).toContain('分辨率 1080p')
    const second = w.find('[data-candidate="cand_2"]')
    expect(second.text()).toContain('不用')
    expect(second.text()).toContain('片名对不上')

    const filter = w.find('[data-decision="rejected"]')
    expect(filter.text()).toContain('1')
    api.candidates.mockResolvedValueOnce({ items: [rejected], next_cursor: null, total: 1 })
    await filter.trigger('click')
    await flushPromises()
    expect(api.candidates).toHaveBeenLastCalledWith(
      'job_s',
      { decision: 'rejected', limit: 50, cursor: null },
      expect.any(AbortSignal),
    )
    expect(w.findAll('[data-candidate]')).toHaveLength(1)
    await w.find('[data-decision="all"]').trigger('click')
    await flushPromises()
    await w.find('[data-test="load-more"]').trigger('click')
    await flushPromises()
    expect(api.candidates).toHaveBeenLastCalledWith(
      'job_s',
      { limit: 50, cursor: 'c2' },
      expect.any(AbortSignal),
    )
  })

  it('结果找不到（多半过期了）写明，给重新搜索；候选还没整理好（409）就接着等', async () => {
    api.searchSummary.mockRejectedValueOnce(new ApiError('expired', 404, 'NOT_FOUND'))
    const w = mountPreview()
    await flushPromises()
    expect(w.find('[data-test="not-found"]').text()).toContain('找不到了')
    await w.find('[data-action="start-search"]').trigger('click')
    expect(w.emitted('start')).toHaveLength(1)
    w.unmount()

    vi.useFakeTimers()
    api.candidates.mockRejectedValueOnce(new ApiError('not ready', 409, 'SEARCH_RESULT_NOT_READY'))
    const v = mountPreview()
    await flushPromises()
    expect(v.find('[data-test="candidates-waiting"]').exists()).toBe(true)
    await vi.advanceTimersByTimeAsync(3000)
    await flushPromises()
    expect(api.candidates).toHaveBeenCalledTimes(2)
    expect(v.findAll('[data-candidate]')).toHaveLength(2)
  })

  it('订阅类任务结束（reloadKey 变了）立刻重读；换了任务从头读、筛选回到全部；「任务详情」交给页面', async () => {
    const w = mountPreview()
    await flushPromises()
    await w.setProps({ reloadKey: 1 })
    await flushPromises()
    expect(api.searchSummary).toHaveBeenCalledTimes(2)
    await w.find('[data-decision="rejected"]').trigger('click')
    await flushPromises()
    await w.setProps({ jobId: 'job_t' })
    await flushPromises()
    expect(api.searchSummary).toHaveBeenLastCalledWith('job_t', expect.any(AbortSignal))
    expect(api.candidates).toHaveBeenLastCalledWith(
      'job_t',
      { limit: 50, cursor: null },
      expect.any(AbortSignal),
    )
    await w.find('[data-action="open-job"]').trigger('click')
    expect(w.emitted('openJob')).toEqual([['job_t']])
    api.searchSummary.mockRejectedValueOnce(new Error('断网'))
    await w.setProps({ reloadKey: 2 })
    await flushPromises()
    expect(w.find('[role="alert"]').text()).toContain('搜索结果没读到')
  })
})
