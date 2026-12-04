// 入库监控页：统计行、待确认卡片、处理记录、范围切换、刷新、监控未开启横幅。
// 只 mock 网络（API）、toast / confirm 与页头外壳，store 与页面组件用真实实现。
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import type { MonitorLog } from '@/features/dedup/api'

const api = {
  scan: { active: vi.fn().mockResolvedValue({ active: false }), status: vi.fn(), start: vi.fn(), cancel: vi.fn(), pause: vi.fn(), resume: vi.fn() },
  groups: { list: vi.fn(), detail: vi.fn(), media: vi.fn() },
  history: { list: vi.fn().mockResolvedValue([]) },
  files: { detail: vi.fn(), recommend: vi.fn(), clean: vi.fn(), thumbnailUrl: vi.fn() },
  clean: { preview: vi.fn(), execute: vi.fn(), batch: vi.fn() },
  monitor: { config: vi.fn(), saveConfig: vi.fn(), logs: vi.fn(), logDetail: vi.fn(), keepNew: vi.fn(), keepOld: vi.fn(), merge: vi.fn(), ignore: vi.fn(), logsBatch: vi.fn() },
  templates: { list: vi.fn(), active: vi.fn(), setActive: vi.fn(), save: vi.fn(), remove: vi.fn() },
}
const toast = { success: vi.fn(), error: vi.fn(), warn: vi.fn(), info: vi.fn() }
const confirm = vi.fn()

vi.mock('@/features/dedup/api', () => ({ useDedupApi: () => api }))
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm }) }))
vi.mock('@/stores/app', () => ({ useAppStore: () => ({ markSynced: vi.fn(), onRefresh: vi.fn(() => vi.fn()) }) }))
vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: reactive({ connected: true, degraded: false }),
    subscribe: vi.fn(() => vi.fn()),
    unsubscribe: vi.fn(),
    onDegradedChange: vi.fn(() => vi.fn()),
  }),
}))
vi.mock('@/features/media/components/MediaShell.vue', () => ({ default: { template: '<header><slot name="actions" /><slot name="stats" /></header>' } }))
vi.mock('@/features/dedup/components/ProgressDock.vue', () => ({ default: { template: '<div />' } }))

const MonitorPage = (await import('@/features/dedup/MonitorPage.vue')).default

const now = Date.now()
const ago = (min: number) => new Date(now - min * 60_000).toISOString()
const L = (id: string, extra: Partial<MonitorLog>): MonitorLog => ({ log_id: id, file_name: '', ...extra })

const pendingLog = L('p1', {
  timestamp: ago(6),
  result: 'pending',
  file_path: '/tv/The Last of Us (2023)/Season 1/The.Last.of.Us.S01E03.2160p.WEB-DL.DV.HEVC.mkv',
  duplicate_of: '/tv/The Last of Us (2023)/Season 1/The.Last.of.Us.S01E03.1080p.WEB-DL.x264.mkv',
  new_score: 86,
  existing_score: 72,
  media_lookup_id: 'tmdb:100088|S01E03',
})
const autoMerged = L('h1', {
  timestamp: ago(60),
  result: 'merged',
  decided_by: 'auto',
  file_path: '/movies/Dune/Dune.Part.Two.2024.2160p.mkv',
  duplicate_of: '/movies/Dune/Dune.Part.Two.2024.1080p.mkv',
})
const manualMerged = L('h2', {
  timestamp: ago(120),
  result: 'merged',
  decided_by: 'manual',
  file_path: '/movies/Oppenheimer/Oppenheimer.2023.1080p.mkv',
  duplicate_of: '/movies/Oppenheimer/Oppenheimer.2023.2160p.mkv',
})
const notified = L('h3', { timestamp: ago(180), result: 'detected', file_path: '/movies/Arrival/Arrival.2016.1080p.mkv', duplicate_of: '/movies/Arrival/Arrival.2016.720p.mkv' })

function routeLogs(by: { day?: MonitorLog[]; pending?: MonitorLog[]; history?: MonitorLog[] } = {}) {
  const day = by.day ?? [pendingLog, autoMerged, manualMerged, notified]
  const pending = by.pending ?? [pendingLog]
  const history = by.history ?? [autoMerged, manualMerged, notified]
  api.monitor.logs.mockImplementation(async (p: { range?: string; result?: string[] }) => {
    if (p.result?.length === 1 && p.result[0] === 'pending') return { items: pending, total: pending.length }
    if (p.range === '24h' && !p.result) return { items: day, total: day.length }
    return { items: history, total: history.length }
  })
}

async function mountPage() {
  const wrapper = mount(MonitorPage, { global: { stubs: { teleport: true, RouterLink: { template: '<a><slot /></a>' } } } })
  await flushPromises()
  return wrapper
}

describe('MonitorPage', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    api.monitor.config.mockResolvedValue({ enabled: true, strategy: 'pending', score_threshold: 0.8 })
    api.groups.media.mockResolvedValue({
      'tmdb:100088|S01E03': { matched: true, kind: 'tv', title: '最后生还者', year: 2023, rating: 8.6, poster_url: '/p.jpg', backdrop_url: null },
    })
    routeLogs()
  })

  it('统计行：24 小时入库重复、待你确认（主数字）、已处理（自动 + 手动）、仅通知；附策略说明', async () => {
    const wrapper = await mountPage()
    const stat = (label: string) => wrapper.findAll('.m-stat').find((s) => s.find('.m-stat-label').text() === label)

    expect(stat('24 小时内入库重复')?.find('.m-stat-value').text()).toBe('4')
    expect(stat('待你确认')?.classes()).toContain('is-hero')
    expect(stat('待你确认')?.find('.m-stat-value').text()).toBe('1')
    expect(stat('已处理')?.find('.m-stat-value').text()).toBe('2')
    expect(stat('仅通知')?.find('.m-stat-value').text()).toBe('1')
    expect(wrapper.get('.m-stats-meta').text()).toContain('加入待确认')
    expect(wrapper.get('.m-stats-meta').text()).toContain('不移动任何文件')
    expect(wrapper.get('.mon-state').text()).toBe('监控已开启')
  })

  it('统计行：策略不是仅通知、24 小时内也没有仅通知的记录时，不显示「仅通知」', async () => {
    routeLogs({ day: [pendingLog, autoMerged], history: [autoMerged] })
    const wrapper = await mountPage()
    const labels = wrapper.findAll('.m-stat-label').map((s) => s.text())

    expect(labels).toContain('已处理')
    expect(labels).not.toContain('仅通知')
  })

  it('统计行：策略是仅通知时，即使 24 小时内没有记录也显示「仅通知 0」', async () => {
    api.monitor.config.mockResolvedValue({ enabled: true, strategy: 'notify', score_threshold: 0.8 })
    routeLogs({ day: [], pending: [], history: [] })
    const wrapper = await mountPage()
    const stat = wrapper.findAll('.m-stat').find((s) => s.find('.m-stat-label').text() === '仅通知')

    expect(stat?.find('.m-stat-value').text()).toBe('0')
  })

  it('待确认卡片：TMDB 片名 + 集号 + 入库时间、新旧版本与评分差；评分高的一侧是主按钮，点击只改记录并刷新', async () => {
    const wrapper = await mountPage()
    const card = wrapper.get('.mon-pcard[data-log-id="p1"]')

    expect(card.get('h3').text()).toContain('最后生还者')
    expect(card.text()).toContain('S01E03 · 第 3 集')
    expect(card.text()).toContain('6 分钟前入库')
    expect(card.get('.mon-delta').text()).toBe('新版高 14 分')
    expect(card.get('.mon-ver.is-new').text()).toContain('4K')
    expect(card.get('.mon-ver.is-new').text()).toContain('DV')
    expect(card.get('.mon-ver.is-old').text()).toContain('1080p')
    const keepNew = card.get('[data-action="keep_new"]')
    expect(keepNew.classes()).toContain('m-btn-primary')
    expect(card.get('[data-action="keep_old"]').classes()).not.toContain('m-btn-primary')

    api.monitor.keepNew.mockResolvedValue({ ok: true })
    api.monitor.logs.mockClear()
    await keepNew.trigger('click')
    await flushPromises()

    expect(confirm).not.toHaveBeenCalled()
    expect(api.monitor.keepNew).toHaveBeenCalledWith('p1')
    expect(api.monitor.logs).toHaveBeenCalledTimes(3)
    expect(toast.success).toHaveBeenCalled()
  })

  it('忽略要先确认，确认框说明不动文件；取消就不发请求', async () => {
    const wrapper = await mountPage()
    const ignore = () => wrapper.get('.mon-pcard[data-log-id="p1"] [data-action="ignore"]')

    confirm.mockResolvedValue(false)
    await ignore().trigger('click')
    await flushPromises()
    expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ message: expect.stringContaining('不会移动或删除文件') }))
    expect(api.monitor.ignore).not.toHaveBeenCalled()

    confirm.mockResolvedValue(true)
    api.monitor.ignore.mockResolvedValue({ ok: true })
    await ignore().trigger('click')
    await flushPromises()
    expect(api.monitor.ignore).toHaveBeenCalledWith('p1')
  })

  it('处理记录：结果 + 谁处理的（自动 / 手动），仅通知没有处理人；版本变化旧 → 新；不含待确认', async () => {
    const wrapper = await mountPage()
    const row = (id: string) => wrapper.get(`.mon-hrow[data-log-id="${id}"]`)

    expect(row('h1').get('.mon-hstatus').text()).toContain('已合并')
    expect(row('h1').get('.mon-hby').text()).toBe('自动')
    expect(row('h2').get('.mon-hby').text()).toBe('手动')
    expect(row('h3').get('.mon-hstatus').text()).toContain('仅通知')
    expect(row('h3').find('.mon-hby').exists()).toBe(false)
    expect(row('h1').get('.mon-hchange').text()).toBe('1080p → 4K')
    expect(wrapper.find('.mon-hrow[data-log-id="p1"]').exists()).toBe(false)
  })

  it('切换时间范围只重拉处理记录，当前范围高亮', async () => {
    const wrapper = await mountPage()
    api.monitor.logs.mockClear()

    await wrapper.get('.mon-range [data-range="7d"]').trigger('click')
    await flushPromises()

    expect(api.monitor.logs).toHaveBeenCalledTimes(1)
    expect(api.monitor.logs).toHaveBeenCalledWith(expect.objectContaining({ range: '7d' }))
    expect(wrapper.get('.mon-range [data-range="7d"]').classes()).toContain('is-active')
    expect(wrapper.get('.mon-range [data-range="30d"]').classes()).not.toContain('is-active')
  })

  it('#monitorRefresh 重拉监控设置与三份记录', async () => {
    const wrapper = await mountPage()
    api.monitor.logs.mockClear()
    api.monitor.config.mockClear()

    await wrapper.get('#monitorRefresh').trigger('click')
    await flushPromises()

    expect(api.monitor.config).toHaveBeenCalledTimes(1)
    expect(api.monitor.logs).toHaveBeenCalledTimes(3)
  })

  it('监控未开启：页头标「已关闭」，横幅可直接打开监控设置', async () => {
    api.monitor.config.mockResolvedValue({ enabled: false, strategy: 'notify', score_threshold: 0.8 })
    routeLogs({ day: [], pending: [], history: [] })
    const wrapper = await mountPage()

    expect(wrapper.get('.mon-state').text()).toBe('监控已关闭')
    const banner = wrapper.get('.mon-off')
    expect(banner.text()).toContain('入库监控没有开启')
    expect(wrapper.find('#mc-enabled').exists()).toBe(false)
    await banner.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.find('#mc-enabled').exists()).toBe(true)
  })
})
