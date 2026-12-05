// tests/unit/features/crawler/store.test.ts —— Crawler store 单元测试
// 覆盖核心数据加载、错误处理、dispose

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { reactive } from 'vue'
import { flushPromises } from '@vue/test-utils'
import type { PosterDetail } from '@/features/crawler/api'

// Mock useApi
vi.mock('@/composables/useApi', () => ({
  useApi: () => ({
    get: vi.fn().mockResolvedValue({}),
    post: vi.fn().mockResolvedValue({}),
    put: vi.fn().mockResolvedValue({}),
    del: vi.fn().mockResolvedValue({}),
  }),
}))

// Mock appStore
const mockMarkSynced = vi.fn()
const mockOnRefresh = vi.fn(() => vi.fn())

type WSHandler = (evt: {
  channel: string
  type: string
  data: Record<string, unknown>
  ts: number
}) => void

let wsSubscriptions: Map<string, WSHandler>
let wsState: { connected: boolean; degraded: boolean }
let wsDegradedHandlers: Set<(degraded: boolean) => void>

function resetWsMock(): void {
  wsSubscriptions = new Map()
  wsState = reactive({ connected: true, degraded: false })
  wsDegradedHandlers = new Set()
}

vi.mock('@/stores/app', () => ({
  useAppStore: () => ({
    markSynced: mockMarkSynced,
    onRefresh: mockOnRefresh,
  }),
}))

vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: wsState,
    subscribe: (channel: string, handler: WSHandler) => {
      wsSubscriptions.set(channel, handler)
      return () => {
        wsSubscriptions.delete(channel)
      }
    },
    unsubscribe: vi.fn(),
    onDegradedChange: (handler: (degraded: boolean) => void) => {
      wsDegradedHandlers.add(handler)
      return () => wsDegradedHandlers.delete(handler)
    },
  }),
}))

// Mock crawler API
const mockApi = {
  meta: vi.fn(),
  posters: {
    list: vi.fn(),
    refresh: vi.fn(),
    sections: vi.fn(),
    detail: vi.fn(),
    deliver: vi.fn(),
    refreshExternalMeta: vi.fn(),
    clearCache: vi.fn(),
  },
  tasks: {
    list: vi.fn(),
    upsert: vi.fn(),
    remove: vi.fn(),
    toggle: vi.fn(),
    run: vi.fn(),
  },
  dash: { get: vi.fn(), live: vi.fn() },
  stats: { sectionStock: vi.fn() },
  settings: { load: vi.fn(), save: vi.fn() },
  imports: {
    preview: vi.fn(),
    apply: vi.fn(),
    jobStatus: vi.fn(),
    active: vi.fn().mockResolvedValue({ active: false, job: null }),
  },
}

vi.mock('@/features/crawler/api', () => ({
  useCrawlerApi: () => mockApi,
  IMPORT_TIMEOUT_MS: 15 * 60 * 1000,
}))

// 全局完成提示：导入终态由 store（全局单一真源，ImportDock 常驻 App.vue）触发 toast，
// 不再依赖停留在 WallPage。断言 store 在 apply done/failed 时调用 toast。
const mockToast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warn: vi.fn(), dismiss: vi.fn() }
vi.mock('@/composables/useToast', () => ({ useToast: () => mockToast }))

// AbortError mock
class MockAbortError extends Error {
  name = 'AbortError'
}
class MockTimeoutError extends Error {
  name = 'TimeoutError'
}
class MockApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly code?: string,
    public readonly details?: unknown,
  ) {
    super(message)
  }
}
vi.mock('@/api/errors', () => ({
  AbortError: MockAbortError,
  TimeoutError: MockTimeoutError,
  ApiError: MockApiError,
}))

const { useCrawlerStore } = await import('@/features/crawler/store')

describe('useCrawlerStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    mockApi.meta.mockResolvedValue({ sources: [{ id: 'sht', label: 'SHT' }] })
    mockApi.posters.list.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 25 })
    mockApi.posters.refresh.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 25 })
    mockApi.posters.sections.mockResolvedValue([])
    mockApi.tasks.list.mockResolvedValue([])
    mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
    mockApi.stats.sectionStock.mockResolvedValue([])
    resetWsMock()
  })

  describe('loadMeta', () => {
    it('加载元数据', async () => {
      const store = useCrawlerStore()
      await store.loadMeta()
      expect(store.meta.sources).toHaveLength(1)
      expect(store.meta.sources[0].id).toBe('sht')
    })
  })

  describe('loadPosters', () => {
    it('正常加载海报列表', async () => {
      mockApi.posters.list.mockResolvedValue({
        items: [{ id: 1, title: 'Test', cover: '/img.jpg', source: 'sht', ts: 1000 }],
        total: 1,
        offset: 0,
        limit: 25,
      })
      const store = useCrawlerStore()
      await store.loadPosters()
      expect(store.wall.posters).toHaveLength(1)
      expect(store.wall.loading).toBe(false)
      expect(store.wall.error).toBeNull()
    })

    it('错误设置 error 字段', async () => {
      mockApi.posters.list.mockRejectedValue(new Error('network'))
      const store = useCrawlerStore()
      await store.loadPosters()
      expect(store.wall.error).toBe('network')
    })

    it('AbortError 不设置 error', async () => {
      mockApi.posters.list.mockRejectedValue(new MockAbortError('cancelled'))
      const store = useCrawlerStore()
      await store.loadPosters()
      expect(store.wall.error).toBeNull()
    })
  })

  describe('openPosterDetail', () => {
    it('merges poster detail number/emby/rank and preview urls into local poster', async () => {
      mockApi.posters.detail.mockResolvedValue({
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/cover.jpg',
        source: 'sht',
        section: '高清中文字幕',
        link: 'https://example.test/t/1',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
        emby: false,
        previewUrls: ['https://img.example/1.jpg'],
        rank: {
          groupKey: 'n:ssis-001',
          bestArticleId: '2',
          candidates: [
            { article_id: '2', score: 86, title: 'SSIS-001 中文字幕 1080p', reasons: ['subtitle'] },
          ],
        },
      })
      const store = useCrawlerStore()
      store.wall.posters = [
        { id: '1', title: 'SSIS-001', cover: '/cover.jpg', source: 'sht', status: 'new', ts: 1000 },
      ]

      await store.openPosterDetail('1')

      expect(store.wall.detail?.number).toBe('SSIS-001')
      expect(store.wall.detail?.previewUrls).toEqual(['https://img.example/1.jpg'])
      expect(store.wall.detail?.rank?.bestArticleId).toBe('2')
      expect(store.wall.posters[0].rank?.candidates?.[0]?.score).toBe(86)
    })

    it('auto refreshes missing external metadata after opening detail', async () => {
      mockApi.posters.detail.mockResolvedValue({
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/cover.jpg',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
        externalMeta: { status: 'missing', provider: 'javdb' },
      })
      mockApi.posters.refreshExternalMeta.mockResolvedValue({
        externalMeta: { status: 'fresh', provider: 'javdb', studio: '自动补全片商' },
      })
      const store = useCrawlerStore()

      await store.openPosterDetail('1')
      await flushPromises()

      expect(mockApi.posters.refreshExternalMeta).toHaveBeenCalledWith('1', { force: false })
      expect(store.wall.detail?.externalMeta?.status).toBe('fresh')
      expect(store.wall.detail?.externalMeta?.studio).toBe('自动补全片商')
    })

    it('auto refreshes stale external metadata while keeping old fields visible', async () => {
      let resolveRefresh!: (value: unknown) => void
      mockApi.posters.detail.mockResolvedValue({
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/cover.jpg',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
        externalMeta: { status: 'stale', provider: 'javdb', studio: '旧片商' },
      })
      mockApi.posters.refreshExternalMeta.mockReturnValue(
        new Promise((resolve) => {
          resolveRefresh = resolve
        }),
      )
      const store = useCrawlerStore()

      await store.openPosterDetail('1')
      await flushPromises()

      expect(mockApi.posters.refreshExternalMeta).toHaveBeenCalledWith('1', { force: false })
      expect(store.wall.detail?.externalMeta?.status).toBe('refreshing')
      expect(store.wall.detail?.externalMeta?.studio).toBe('旧片商')
      resolveRefresh({ externalMeta: { status: 'fresh', provider: 'javdb', studio: '新片商' } })
      await flushPromises()
      expect(store.wall.detail?.externalMeta?.studio).toBe('新片商')
    })

    it('auto refreshes when externalMeta is absent', async () => {
      mockApi.posters.detail.mockResolvedValue({
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/cover.jpg',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
      })
      mockApi.posters.refreshExternalMeta.mockResolvedValue({
        externalMeta: { status: 'fresh', provider: 'javdb', director: '导演A' },
      })
      const store = useCrawlerStore()

      await store.openPosterDetail('1')
      await flushPromises()

      expect(mockApi.posters.refreshExternalMeta).toHaveBeenCalledWith('1', { force: false })
      expect(store.wall.detail?.externalMeta?.director).toBe('导演A')
    })

    it('auto refreshes failed external metadata', async () => {
      mockApi.posters.detail.mockResolvedValue({
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/cover.jpg',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
        externalMeta: { status: 'failed', provider: 'javdb', errorMessage: 'provider_blocked' },
      })
      mockApi.posters.refreshExternalMeta.mockResolvedValue({
        externalMeta: { status: 'fresh', provider: 'javdb', label: '发行商A' },
      })
      const store = useCrawlerStore()

      await store.openPosterDetail('1')
      await flushPromises()

      expect(mockApi.posters.refreshExternalMeta).toHaveBeenCalledWith('1', { force: false })
      expect(store.wall.detail?.externalMeta?.label).toBe('发行商A')
    })

    it('does not auto refresh fresh external metadata after opening detail', async () => {
      mockApi.posters.detail.mockResolvedValue({
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/cover.jpg',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
        externalMeta: { status: 'fresh', provider: 'javdb', studio: '已有片商' },
      })
      const store = useCrawlerStore()

      await store.openPosterDetail('1')
      await flushPromises()

      expect(mockApi.posters.refreshExternalMeta).not.toHaveBeenCalled()
      expect(store.wall.detail?.externalMeta?.studio).toBe('已有片商')
    })

    it('does not auto refresh when detail number is blank after trim', async () => {
      mockApi.posters.detail.mockResolvedValue({
        id: '1',
        tid: '1',
        title: '无番号标题',
        cover: '/cover.jpg',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: '   ',
        externalMeta: { status: 'missing', provider: 'javdb' },
      })
      const store = useCrawlerStore()

      await store.openPosterDetail('1')
      await flushPromises()

      expect(mockApi.posters.refreshExternalMeta).not.toHaveBeenCalled()
    })

    it('restores previous external metadata when automatic refresh rejects', async () => {
      mockApi.posters.detail.mockResolvedValue({
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/cover.jpg',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
        externalMeta: { status: 'stale', provider: 'javdb', studio: '旧片商' },
      })
      mockApi.posters.refreshExternalMeta.mockRejectedValue(new Error('network down'))
      const store = useCrawlerStore()

      await store.openPosterDetail('1')
      await flushPromises()

      expect(store.wall.detail?.externalMeta?.status).toBe('stale')
      expect(store.wall.detail?.externalMeta?.studio).toBe('旧片商')
    })

    it('leaves failed metadata instead of stuck refreshing when automatic refresh rejects without previous metadata', async () => {
      mockApi.posters.detail.mockResolvedValue({
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/cover.jpg',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
      })
      mockApi.posters.refreshExternalMeta.mockRejectedValue(new Error('network down'))
      const store = useCrawlerStore()

      await store.openPosterDetail('1')
      await flushPromises()

      expect(store.wall.detail?.externalMeta?.status).toBe('failed')
      expect(store.wall.detail?.externalMeta?.errorMessage).toBe('network down')
    })

    it('deduplicates automatic external metadata refresh for the same poster while in flight', async () => {
      let resolveRefresh!: (value: unknown) => void
      mockApi.posters.detail.mockResolvedValue({
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/cover.jpg',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
        externalMeta: { status: 'missing', provider: 'javdb' },
      })
      mockApi.posters.refreshExternalMeta.mockReturnValue(
        new Promise((resolve) => {
          resolveRefresh = resolve
        }),
      )
      const store = useCrawlerStore()

      await store.openPosterDetail('1')
      await store.openPosterDetail('1')
      await flushPromises()

      expect(mockApi.posters.refreshExternalMeta).toHaveBeenCalledTimes(1)
      resolveRefresh({ externalMeta: { status: 'fresh', provider: 'javdb', studio: '片商' } })
      await flushPromises()
    })

    it('does not write fetched metadata into a closed detail after automatic refresh resolves', async () => {
      let resolveRefresh!: (value: unknown) => void
      mockApi.posters.detail.mockResolvedValue({
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/cover.jpg',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
        externalMeta: { status: 'missing', provider: 'javdb' },
      })
      mockApi.posters.refreshExternalMeta.mockReturnValue(
        new Promise((resolve) => {
          resolveRefresh = resolve
        }),
      )
      const store = useCrawlerStore()

      await store.openPosterDetail('1')
      await flushPromises()
      expect(store.wall.detail?.externalMeta?.status).toBe('refreshing')

      store.closePosterDetail()
      resolveRefresh({ externalMeta: { status: 'fresh', provider: 'javdb', studio: '不应写入隐藏详情' } })
      await flushPromises()

      expect(store.wall.detailOpen).toBe(false)
      expect(store.wall.detail?.externalMeta?.status).toBe('missing')
      expect(store.wall.detail?.externalMeta?.studio).toBeUndefined()
    })

    it('ignores stale detail responses after switching to another poster', async () => {
      let resolveFirst!: (value: PosterDetail) => void
      let resolveSecond!: (value: PosterDetail) => void
      const first = new Promise<PosterDetail>((resolve) => {
        resolveFirst = resolve
      })
      const second = new Promise<PosterDetail>((resolve) => {
        resolveSecond = resolve
      })
      mockApi.posters.detail.mockImplementation((id: string) => (id === '1' ? first : second))
      mockApi.posters.refreshExternalMeta.mockResolvedValue({
        externalMeta: { status: 'fresh', provider: 'javdb', studio: '不应触发旧请求补全' },
      })
      const store = useCrawlerStore()

      const firstOpen = store.openPosterDetail('1')
      await flushPromises()
      const secondOpen = store.openPosterDetail('2')
      resolveSecond({
        id: '2',
        tid: '2',
        title: 'SSIS-002',
        cover: '/cover-2.jpg',
        source: 'sht',
        status: 'new',
        ts: 2000,
        number: 'SSIS-002',
        externalMeta: { status: 'fresh', provider: 'javdb', studio: 'B片商' },
      } as PosterDetail)
      await secondOpen
      await flushPromises()

      expect(store.wall.detail?.id).toBe('2')
      expect(store.wall.detail?.externalMeta?.studio).toBe('B片商')

      resolveFirst({
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/cover-1.jpg',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
        externalMeta: { status: 'missing', provider: 'javdb' },
      } as PosterDetail)
      await firstOpen
      await flushPromises()

      expect(store.wall.detail?.id).toBe('2')
      expect(store.wall.detail?.externalMeta?.studio).toBe('B片商')
      expect(mockApi.posters.refreshExternalMeta).not.toHaveBeenCalled()
    })
  })

  describe('deliverPoster', () => {
    it('保留后端错误码，避免投递失败只显示泛化文案', async () => {
      mockApi.posters.deliver.mockRejectedValue(
        Object.assign(new Error('115_disabled'), {
          code: 'DELIVER_TARGET_DISABLED',
          details: { hint: '请配置 115 Cookie' },
        }),
      )
      const store = useCrawlerStore()

      const result = await store.deliverPoster('1')

      expect(result).toEqual({
        ok: false,
        detail: '115_disabled（DELIVER_TARGET_DISABLED）',
      })
    })

    it('保留已存在任务的状态，供页面区分已完成与真正失败', async () => {
      mockApi.posters.deliver.mockResolvedValue({
        queued: false,
        already: true,
        status: 'success',
        provider: '115',
      })
      const store = useCrawlerStore()

      const result = await store.deliverPoster('1')

      expect(result).toEqual({
        ok: true,
        queued: false,
        already: true,
        status: 'success',
        deliverTo: '115',
      })
    })
  })

  describe('loadTasks', () => {
    it('正常加载任务列表', async () => {
      mockApi.tasks.list.mockResolvedValue([
        { id: 't1', name: 'Task1', enabled: true, sources: ['sht'], sections: [], freq: 'daily' },
      ])
      const store = useCrawlerStore()
      await store.loadTasks()
      expect(store.tasks.items).toHaveLength(1)
      expect(store.tasks.loading).toBe(false)
    })

    it('错误设置 error', async () => {
      mockApi.tasks.list.mockRejectedValue(new Error('fail'))
      const store = useCrawlerStore()
      await store.loadTasks()
      expect(store.tasks.error).toBe('fail')
    })

    it('WebSocket degraded 后定时刷新任务列表兜底，dispose 后停止', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([
          { id: 't1', name: 'Task1', enabled: true, sources: ['sht'], sections: [], freq: 'daily' },
        ])
        const store = useCrawlerStore()
        await store.loadTasks()

        expect(wsSubscriptions.has('crawler.tasks')).toBe(true)
        mockApi.tasks.list.mockClear()
        wsState.degraded = true
        wsDegradedHandlers.forEach((handler) => handler(true))

        await vi.waitFor(() => {
          expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
        })

        await vi.advanceTimersByTimeAsync(5_000)
        expect(mockApi.tasks.list).toHaveBeenCalledTimes(2)

        store.dispose()
        mockApi.tasks.list.mockClear()
        await vi.advanceTimersByTimeAsync(10_000)
        expect(mockApi.tasks.list).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
      }
    })

    // 离开任务页前发出的任务列表请求，离开后才回来：不能在 dispose 之后重新订阅推送
    // （例如最后一个运行结束触发的刷新，切页取消之后才发出，不在被取消之列）
    it('离开任务页前发出、离开后才回来的任务列表请求不重新订阅推送；回到任务页照常订阅', async () => {
      let resolveList: (v: unknown) => void = () => {}
      mockApi.tasks.list.mockReturnValueOnce(new Promise((resolve) => (resolveList = resolve)))
      const store = useCrawlerStore()
      const pending = store.loadTasks()
      store.dispose()
      resolveList([])
      await pending
      expect(wsSubscriptions.has('crawler.tasks')).toBe(false)

      await store.loadTasks()
      expect(wsSubscriptions.has('crawler.tasks')).toBe(true)
    })

    // 推送、运行结束、轮询停止都会刷新任务列表：同时触发时合并成一次，再补一次拿最新；
    // 先发的请求后回来时不能盖掉后发的结果
    it('同时触发的多次刷新合并成一次请求再补一次，结果以最后一次为准', async () => {
      const resolvers: Array<(v: unknown) => void> = []
      mockApi.tasks.list.mockImplementation(() => new Promise((resolve) => resolvers.push(resolve)))
      const store = useCrawlerStore()
      const calls = [store.loadTasks(), store.loadTasks(), store.loadTasks()]
      expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)

      resolvers[0]([{ id: 'old', name: 'Old', enabled: true, sources: [], sections: [], freq: 'daily' }])
      await flushPromises()
      expect(mockApi.tasks.list).toHaveBeenCalledTimes(2)
      resolvers[1]([{ id: 'new', name: 'New', enabled: true, sources: [], sections: [], freq: 'daily' }])
      await Promise.all(calls)

      expect(mockApi.tasks.list).toHaveBeenCalledTimes(2)
      expect(store.tasks.items.map((t) => t.id)).toEqual(['new'])
      expect(store.tasks.loading).toBe(false)
    })
  })

  describe('dash defaults', () => {
    it('defaults dashboard trend to month so migrated historical data is visible first', () => {
      const store = useCrawlerStore()
      expect(store.dash.range).toBe('month')
    })
  })

  describe('loadDashboard', () => {
    it('正常加载仪表盘数据', async () => {
      mockApi.dash.get.mockResolvedValue({
        sections: [{ name: 'test', value: 10 }],
        daily: [{ date: '2026-01-01', total: 5 }],
      })
      const store = useCrawlerStore()
      await store.loadDashboard()
      expect(store.dash.data).not.toBeNull()
      expect(store.dash.data!.sections).toHaveLength(1)
    })

    it('错误设置 error', async () => {
      mockApi.dash.get.mockRejectedValue(new Error('timeout'))
      const store = useCrawlerStore()
      await store.loadDashboard()
      expect(store.dash.error).toBe('timeout')
    })

    // 每个运行结束、推送、轮询停止都会整份刷新仪表盘（档位不是 day 时一次两个请求）：同时触发时合并
    it('同时触发的多次刷新合并成一轮请求，再补一轮拿最新', async () => {
      const resolvers: Array<(v: unknown) => void> = []
      mockApi.dash.get.mockImplementation(() => new Promise((resolve) => resolvers.push(resolve)))
      const store = useCrawlerStore()
      const calls = [store.loadDashboard(), store.loadDashboard(), store.loadDashboard()]
      expect(mockApi.dash.get).toHaveBeenCalledTimes(2) // month + day

      resolvers.splice(0).forEach((resolve) => resolve({ sections: [], daily: [] }))
      await flushPromises()
      expect(mockApi.dash.get).toHaveBeenCalledTimes(4)
      resolvers.splice(0).forEach((resolve) => resolve({ sections: [], daily: [] }))
      await Promise.all(calls)
      expect(mockApi.dash.get).toHaveBeenCalledTimes(4)
      expect(store.dash.loading).toBe(false)
    })

    it('请求在路上时切了档位，旧档位的结果不写进趋势', async () => {
      const pending: Record<string, Array<(v: unknown) => void>> = {}
      mockApi.dash.get.mockImplementation((range: string) => new Promise((resolve) => (pending[range] ??= []).push(resolve)))
      const store = useCrawlerStore()
      const first = store.loadDashboard() // range=month
      store.setDashRange('week')

      pending.month.shift()!({ sections: [], daily: [{ date: 'month-data', total: 1 }] })
      pending.day.shift()!({ sections: [], daily: [] })
      await flushPromises()
      expect(store.dash.data?.daily?.[0]?.date).not.toBe('month-data')

      pending.week.shift()!({ sections: [], daily: [{ date: 'week-data', total: 2 }] })
      pending.day.shift()!({ sections: [], daily: [] })
      await first
      expect(store.dash.data?.daily?.[0]?.date).toBe('week-data')
    })
  })

  describe('loadDbStock', () => {
    it('正常加载库存数据', async () => {
      mockApi.stats.sectionStock.mockResolvedValue([{ name: 'sec1', value: 100 }])
      const store = useCrawlerStore()
      await store.loadDbStock()
      expect(store.dash.dbStock).toHaveLength(1)
    })
  })

  describe('task operations', () => {
    it('toggleTask 调用 API', async () => {
      mockApi.tasks.toggle.mockResolvedValue({ ok: true })
      mockApi.tasks.list.mockResolvedValue([])
      const store = useCrawlerStore()
      store.tasks.items = [
        { id: 't1', name: 'T', enabled: true, sources: [], sections: [], freq: 'daily' },
      ] as any // eslint-disable-line @typescript-eslint/no-explicit-any
      await store.toggleTask('t1', false)
      expect(mockApi.tasks.toggle).toHaveBeenCalledWith('t1', false)
    })

    it('deleteTask 调用 API 并从列表移除', async () => {
      mockApi.tasks.remove.mockResolvedValue({ ok: true })
      const store = useCrawlerStore()
      store.tasks.items = [
        { id: 't1', name: 'T', enabled: true, sources: [], sections: [], freq: 'daily' },
      ] as any // eslint-disable-line @typescript-eslint/no-explicit-any
      const result = await store.deleteTask('t1')
      expect(mockApi.tasks.remove).toHaveBeenCalledWith('t1')
      expect(store.tasks.items).toHaveLength(0)
      expect(result.ok).toBe(true)
    })

    it('runTask 调用 API', async () => {
      mockApi.tasks.run.mockResolvedValue({ got: 5 })
      const store = useCrawlerStore()
      const result = await store.runTask('t1')
      expect(mockApi.tasks.run).toHaveBeenCalledWith('t1')
      expect(result.got).toBe(5)
    })

    // 后端同步跑完才返回；等不到结果（超时 / 切页取消）时抓取仍在后台进行，不能报失败
    // 超时只说明这次没等到结果：抓取多半还在跑或在排队，刷新任务卡和「正在抓取」（含排队数）；
    // 整份仪表盘等它真正跑完（结束推送或轮询发现）再拉
    it('runTask 请求超时时视为仍在后台运行，刷新任务和「正在抓取」，不拉整份仪表盘', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.run.mockRejectedValue(new MockTimeoutError('请求超时'))
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
        mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 't1', progress_text: '3 / 9' }, queued: 0 })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()
        const result = await store.runTask('t1')
        expect(result).toEqual({ ok: true, running: true })
        await vi.advanceTimersByTimeAsync(1_000)
        expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
        expect(mockApi.dash.live).toHaveBeenCalledTimes(1)
        expect(mockApi.dash.get).not.toHaveBeenCalled()
        expect(store.liveRun?.plan_id).toBe('t1')
      } finally {
        vi.useRealTimers()
      }
    })

    // 取消只来自切路由（main.ts 的 router.beforeEach），这时任务页正在卸载：
    // 不能再拉任务列表，否则列表回来时会在 dispose 之后重新订阅推送
    it('runTask 请求被切页取消时视为仍在后台运行，且不再刷新、不重新订阅推送', async () => {
      let rejectRun: (e: unknown) => void = () => {}
      mockApi.tasks.run.mockReturnValue(new Promise((_, reject) => (rejectRun = reject)))
      mockApi.tasks.list.mockResolvedValue([])
      mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
      const store = useCrawlerStore()
      await store.loadTasks()
      await store.loadDashboard()
      mockApi.tasks.list.mockClear()
      mockApi.dash.get.mockClear()
      // 真实环境里任务列表要走一趟网络，回来时任务页已经卸载
      let resolveList: (v: unknown) => void = () => {}
      mockApi.tasks.list.mockReturnValueOnce(new Promise((resolve) => (resolveList = resolve)))

      const pending = store.runTask('t1')
      rejectRun(new MockAbortError('请求已取消'))
      const result = await pending
      store.dispose()
      resolveList([])
      await flushPromises()

      expect(result).toEqual({ ok: true, running: true })
      expect(wsSubscriptions.has('crawler.tasks')).toBe(false)
      expect(mockApi.tasks.list).not.toHaveBeenCalled()
      expect(mockApi.dash.get).not.toHaveBeenCalled()
    })

    // 批量运行是逐个 await 的，离开任务页后后面的任务还会接着跑完
    it('离开任务页后才跑完或超时的运行不再刷新任务和仪表盘', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        store.dispose()
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()

        // 跑得比「先行刷新」的 1.5 秒久的一次成功运行
        let finish: (v: unknown) => void = () => {}
        mockApi.tasks.run.mockReturnValueOnce(new Promise((resolve) => (finish = resolve)))
        const first = store.runTask('t1')
        await vi.advanceTimersByTimeAsync(2_000)
        finish({ got: 1 })
        await first
        mockApi.tasks.run.mockRejectedValueOnce(new MockTimeoutError('请求超时'))
        expect(await store.runTask('t2')).toEqual({ ok: true, running: true })
        await vi.advanceTimersByTimeAsync(5_000)

        expect(mockApi.tasks.list).not.toHaveBeenCalled()
        expect(mockApi.dash.get).not.toHaveBeenCalled()
        expect(wsSubscriptions.has('crawler.tasks')).toBe(false)
      } finally {
        vi.useRealTimers()
      }
    })

    // 该计划的定时抓取还在进行时后端不再起一个 run 一起抓（PLAN_RUN_BUSY）：不算失败，抓取确实还在后台
    it('runTask 遇到定时抓取还在进行时视为仍在后台运行，并标记 busy', async () => {
      mockApi.tasks.run.mockRejectedValue(new MockApiError('该计划的定时抓取还在进行', 400, 'PLAN_RUN_BUSY'))
      const store = useCrawlerStore()
      const result = await store.runTask('t1')
      expect(result).toEqual({ ok: true, running: true, busy: true })
    })

    // 定时 run 只在等重试时后端把重试提前（仍是 PLAN_RUN_BUSY）：带上几个页面、多久后重试，提示要说清
    it('runTask 遇到定时抓取在等重试时带回重试信息', async () => {
      const details = { run_id: 'r1', trigger: 'cron', retry_jobs: 2, expedited_jobs: 2, retry_in_s: 150 }
      mockApi.tasks.run.mockRejectedValue(new MockApiError('定时抓取有 2 个页面抓失败在等重试', 200, 'PLAN_RUN_BUSY', details))
      const store = useCrawlerStore()
      const result = await store.runTask('t1')
      expect(result).toEqual({ ok: true, running: true, busy: true, retry: { jobs: 2, expedited: 2, inS: 150 } })
    })

    // 挡住这次的是上一次立即运行（剩下的作业还在后台 worker 手里），不是定时抓取：提示要说对
    it('runTask 遇到上一轮立即运行还在后台抓时标记 busyManual', async () => {
      const details = { run_id: 'r1', trigger: 'manual' }
      mockApi.tasks.run.mockRejectedValue(new MockApiError('该计划的上一轮立即运行还在后台抓取', 400, 'PLAN_RUN_BUSY', details))
      const store = useCrawlerStore()
      expect(await store.runTask('t1')).toEqual({ ok: true, running: true, busy: true, busyManual: true })
    })

    // 采集服务开着时立即运行跑完自己那段就返回，剩下的作业还在后台 worker 手里：不能报「完成，抓到 N 条」
    it('runTask 返回时这一轮还没跑完，按仍在后台处理', async () => {
      mockApi.tasks.run.mockResolvedValue({ got: 1, run_status: 'running', workers_active: true })
      const store = useCrawlerStore()
      expect(await store.runTask('t1')).toEqual({ ok: true, running: true })
    })

    // 采集服务没在跑：剩下的作业没人领，不能说成「还在后台抓取」
    it('runTask 返回时这一轮没跑完、也没有 worker 接着跑，标记 stranded', async () => {
      mockApi.tasks.run.mockResolvedValue({ got: 1, run_status: 'running', workers_active: false })
      const store = useCrawlerStore()
      expect(await store.runTask('t1')).toEqual({ ok: true, running: true, stranded: true })
    })

    it('runTask 返回时这一轮已经跑完，照常带回入库数', async () => {
      mockApi.tasks.run.mockResolvedValue({ got: 7, run_status: 'success', workers_active: true })
      const store = useCrawlerStore()
      expect(await store.runTask('t1')).toEqual({ ok: true, got: 7 })
    })

    // 没跑完时先刷新任务卡和「正在抓取」，整份仪表盘等这一轮跑完的结束推送再拉
    it('runTask 返回时这一轮还没跑完，只刷新任务卡和正在抓取', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.run.mockResolvedValue({ got: 1, run_status: 'running', workers_active: true })
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()
        mockApi.dash.live.mockClear()
        await store.runTask('t1')
        await vi.advanceTimersByTimeAsync(1_000)
        expect(mockApi.tasks.list).toHaveBeenCalled()
        expect(mockApi.dash.live).toHaveBeenCalled()
        expect(mockApi.dash.get).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
      }
    })

    it('runTask 后端明确报错时仍返回失败', async () => {
      mockApi.tasks.run.mockRejectedValue(new Error('plan_not_found'))
      const store = useCrawlerStore()
      const result = await store.runTask('t1')
      expect(result.ok).toBe(false)
      expect(result.detail).toBe('plan_not_found')
    })

    // 和结束推送放进同一个合并窗口（见「结束推送和立即运行的结果同时到」）
    it('runTask 成功后刷新仪表盘（24 小时入库、节律钟、正在抓取）', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.run.mockResolvedValue({ got: 5 })
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        mockApi.dash.get.mockClear()
        await store.runTask('t1')
        await vi.advanceTimersByTimeAsync(1_000)
        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
      } finally {
        vi.useRealTimers()
      }
    })

    it('runTask 发出后不等结果先查一次「正在抓取」（轻量端点，不拉整份仪表盘），及时出现', async () => {
      vi.useFakeTimers()
      try {
        let finish: (v: unknown) => void = () => {}
        mockApi.tasks.run.mockReturnValue(new Promise((resolve) => (finish = resolve)))
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
        mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 't1', progress_text: '0 / 2' }, queued: 0 })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        mockApi.dash.get.mockClear()
        const pending = store.runTask('t1')
        await vi.advanceTimersByTimeAsync(2_000)
        expect(mockApi.dash.live).toHaveBeenCalledTimes(1)
        expect(mockApi.dash.get).not.toHaveBeenCalled()
        expect(store.liveRun?.plan_id).toBe('t1')
        finish({ got: 1 })
        await pending
      } finally {
        vi.useRealTimers()
      }
    })

    it('同时运行多个任务时只查一次「正在抓取」，没拿到结果的任务记为待处理', async () => {
      vi.useFakeTimers()
      try {
        const finish: Record<string, (v: unknown) => void> = {}
        mockApi.tasks.run.mockImplementation((id: string) => new Promise((resolve) => (finish[id] = resolve)))
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
        mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 'a' }, queued: 2 })
        const store = useCrawlerStore()
        await store.loadTasks()
        const runs = ['a', 'b', 'c'].map((id) => store.runTask(id))
        expect([...store.pendingRuns].sort()).toEqual(['a', 'b', 'c'])
        await vi.advanceTimersByTimeAsync(2_000)
        expect(mockApi.dash.live).toHaveBeenCalledTimes(1)
        expect(store.dash.queued).toBe(2)

        finish.a({ got: 1 })
        await vi.advanceTimersByTimeAsync(0)
        expect([...store.pendingRuns].sort()).toEqual(['b', 'c'])
        finish.b({ got: 1 })
        finish.c({ got: 1 })
        await Promise.all(runs)
        expect(store.pendingRuns.size).toBe(0)
      } finally {
        vi.useRealTimers()
      }
    })

    it('轻量端点失败时保留上一次的「正在抓取」', async () => {
      mockApi.dash.live.mockResolvedValueOnce({ live_run: { plan_id: 'a', progress_text: '1 / 3' }, queued: 1 })
      const store = useCrawlerStore()
      await store.loadLiveRun()
      mockApi.dash.live.mockRejectedValueOnce(new Error('404'))
      await store.loadLiveRun()

      expect(store.liveRun?.progress_text).toBe('1 / 3')
      expect(store.dash.queued).toBe(1)
    })
  })

  describe('crawler.tasks 推送', () => {
    // 后端推送的是一次 run 的状态（id = run_id，另带 plan_id / status / summary），不是完整任务
    const runEvent = (status: string) => ({
      channel: 'crawler.tasks',
      type: 'task.updated',
      ts: Date.now() / 1000,
      data: { task: { id: 'run-9', plan_id: 't1', status, summary: {} } },
    })

    it('run 状态推送不会把 run 当成新任务追加，而是重新拉取任务与仪表盘；开始和结束连着到时只刷新一次', async () => {
      vi.useFakeTimers()
      try {
        const t1 = { id: 't1', name: 'Task1', enabled: true, sources: ['sht'], sections: [], freq: 'daily' }
        mockApi.tasks.list.mockResolvedValue([t1])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
        mockApi.dash.live.mockResolvedValue({ live_run: null, queued: 0 })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()

        const handler = wsSubscriptions.get('crawler.tasks')!
        handler(runEvent('running'))
        handler(runEvent('success'))
        expect(store.tasks.items.map((t) => t.id)).toEqual(['t1'])

        await vi.advanceTimersByTimeAsync(1_000)
        expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
        // 整份仪表盘只拉一轮：所选档位 + day 各一次
        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
        expect(mockApi.dash.live).not.toHaveBeenCalled()
        expect(store.tasks.items.map((t) => t.id)).toEqual(['t1'])
      } finally {
        vi.useRealTimers()
      }
    })

    // run 开始时入库量、节律、板块都还没变，只有「正在抓取」变了；整份仪表盘要扫 41 万行，留到结束再拉
    it('run 开始的推送只刷新任务卡和「正在抓取」，不拉整份仪表盘', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
        mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 't1', progress_text: '0 / 2' }, queued: 1 })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()

        wsSubscriptions.get('crawler.tasks')!(runEvent('running'))
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
        expect(mockApi.dash.live).toHaveBeenCalledTimes(1)
        expect(mockApi.dash.get).not.toHaveBeenCalled()
        expect(store.liveRun?.plan_id).toBe('t1')
        expect(store.dash.queued).toBe(1)
      } finally {
        vi.useRealTimers()
      }
    })

    // 批量运行时一个跑完紧接着下一个开始：上一个结束拉过整份仪表盘，下一个开始仍只查「正在抓取」
    it('上一个 run 结束拉过整份仪表盘后，下一个 run 开始的推送仍只查「正在抓取」', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
        mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 't2', progress_text: '0 / 1' }, queued: 0 })
        const store = useCrawlerStore()
        await store.loadTasks()
        const handler = wsSubscriptions.get('crawler.tasks')!
        handler(runEvent('success'))
        await vi.advanceTimersByTimeAsync(1_000)
        mockApi.dash.get.mockClear()
        mockApi.dash.live.mockClear()

        handler({ ...runEvent('running'), data: { task: { id: 'run-10', plan_id: 't2', status: 'running', summary: {} } } })
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.dash.get).not.toHaveBeenCalled()
        expect(mockApi.dash.live).toHaveBeenCalledTimes(1)
        expect(store.liveRun?.plan_id).toBe('t2')
      } finally {
        vi.useRealTimers()
      }
    })

    // 手动运行跑完时，结束推送和「立即运行」的结果几乎同时到：两边各拉一次就是两份整仪表盘
    it('结束推送和立即运行的结果同时到时，整份仪表盘只拉一次', async () => {
      vi.useFakeTimers()
      try {
        let finish: (v: unknown) => void = () => {}
        mockApi.tasks.run.mockReturnValue(new Promise((resolve) => (finish = resolve)))
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
        mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 't1', progress_text: '1 / 2' }, queued: 0 })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        const pending = store.runTask('t1')
        await vi.advanceTimersByTimeAsync(2_000)
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()

        wsSubscriptions.get('crawler.tasks')!(runEvent('success'))
        finish({ got: 3 })
        await pending
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
        expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
      } finally {
        vi.useRealTimers()
      }
    })

    // 后端先发结束推送（try_finalize_run），再等跑完通知（TG）发完、查完任务卡才返回立即运行的结果：
    // 通知慢时结果比推送晚到，合并窗口早就拉过了
    it('立即运行的结果比结束推送晚到时（跑完通知慢），整份仪表盘也只拉一次', async () => {
      vi.useFakeTimers()
      try {
        let finish: (v: unknown) => void = () => {}
        mockApi.tasks.run.mockReturnValue(new Promise((resolve) => (finish = resolve)))
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: null })
        mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 't1', progress_text: '1 / 2' }, queued: 0 })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        const pending = store.runTask('t1')
        await vi.advanceTimersByTimeAsync(2_000)
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()

        wsSubscriptions.get('crawler.tasks')!(runEvent('success'))
        await vi.advanceTimersByTimeAsync(2_000)
        finish({ got: 3 })
        await pending
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
        expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
      } finally {
        vi.useRealTimers()
      }
    })

    // 这个任务之前跑完过（定时 run 的结束推送在立即运行发出前就到了）：看的是请求路上有没有新的一条
    it('这个任务之前就有结束推送时，结果比这次的结束推送晚到，整份仪表盘也只拉一次', async () => {
      vi.useFakeTimers()
      try {
        let finish: (v: unknown) => void = () => {}
        mockApi.tasks.run.mockReturnValue(new Promise((resolve) => (finish = resolve)))
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: null })
        mockApi.dash.live.mockResolvedValue({ live_run: null, queued: 0 })
        const store = useCrawlerStore()
        await store.loadTasks()
        const handler = wsSubscriptions.get('crawler.tasks')!
        handler(runEvent('success'))
        await vi.advanceTimersByTimeAsync(1_000)

        const pending = store.runTask('t1')
        await vi.advanceTimersByTimeAsync(2_000)
        mockApi.dash.get.mockClear()
        handler(runEvent('success'))
        await vi.advanceTimersByTimeAsync(2_000)
        finish({ got: 1 })
        await pending
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
      } finally {
        vi.useRealTimers()
      }
    })

    // 跑完通知关了或很快时结果先到，结束推送要经队列转发、随后才到：并进同一个合并窗口
    it('立即运行的结果先到、结束推送随后才到时，任务和整份仪表盘各只拉一次', async () => {
      vi.useFakeTimers()
      try {
        let finish: (v: unknown) => void = () => {}
        mockApi.tasks.run.mockReturnValue(new Promise((resolve) => (finish = resolve)))
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: null })
        mockApi.dash.live.mockResolvedValue({ live_run: null, queued: 0 })
        const store = useCrawlerStore()
        await store.loadTasks()
        const pending = store.runTask('t1')
        await vi.advanceTimersByTimeAsync(2_000)
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()

        finish({ got: 3 })
        await pending
        await vi.advanceTimersByTimeAsync(100)
        wsSubscriptions.get('crawler.tasks')!(runEvent('success'))
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
        expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
      } finally {
        vi.useRealTimers()
      }
    })

    // 推送队列满时后端会丢推送：只有这个任务、发出之后的结束推送才说明已经拉过
    it('请求路上只收到开始推送、别的任务的结束推送（发出前到的旧推送也不算）时，结果回来照常拉整份仪表盘', async () => {
      vi.useFakeTimers()
      try {
        let finish: (v: unknown) => void = () => {}
        mockApi.tasks.run.mockReturnValue(new Promise((resolve) => (finish = resolve)))
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: null })
        mockApi.dash.live.mockResolvedValue({ live_run: null, queued: 0 })
        const store = useCrawlerStore()
        await store.loadTasks()
        const handler = wsSubscriptions.get('crawler.tasks')!
        handler(runEvent('success'))
        await vi.advanceTimersByTimeAsync(1_000)

        const pending = store.runTask('t1')
        handler(runEvent('running'))
        handler({ ...runEvent('success'), data: { task: { id: 'run-11', plan_id: 't2', status: 'success', summary: {} } } })
        await vi.advanceTimersByTimeAsync(1_000)
        mockApi.dash.get.mockClear()
        finish({ got: 2 })
        await pending
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
      } finally {
        vi.useRealTimers()
      }
    })

    it('推送后紧接着离开任务页，合并窗口里待做的刷新取消', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()

        wsSubscriptions.get('crawler.tasks')!(runEvent('success'))
        store.dispose()
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.tasks.list).not.toHaveBeenCalled()
        expect(mockApi.dash.get).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
      }
    })

    it('离开任务页时一并丢掉待做的整份刷新，回来后 run 开始的推送仍只查「正在抓取」', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [] })
        mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 't1', progress_text: '0 / 2' }, queued: 0 })
        const store = useCrawlerStore()
        await store.loadTasks()
        wsSubscriptions.get('crawler.tasks')!(runEvent('success'))
        store.dispose()
        // 回到任务页：重新加载任务列表时重新订阅推送
        await store.loadTasks()
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()
        mockApi.dash.live.mockClear()

        wsSubscriptions.get('crawler.tasks')!(runEvent('running'))
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.dash.get).not.toHaveBeenCalled()
        expect(mockApi.dash.live).toHaveBeenCalledTimes(1)
      } finally {
        vi.useRealTimers()
      }
    })
  })

  // 任务页「正在抓取」轮询停下（跑完、排队清空、点的运行都有了结果）时补一次刷新：只有轻量端点
  // 先看到跑完时才要补；结束推送 / 立即运行的结果已经拉过整份仪表盘（它看到的就是跑完的状态）时不再重复拉
  describe('轮询停止后的补刷新', () => {
    it('整份仪表盘已经是跑完后的状态时不再重复拉', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 't1', progress_text: '1 / 2' }, queued: 0 })
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: null })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadLiveRun()
        await store.loadDashboard()
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()
        mockApi.dash.live.mockClear()

        store.refreshAfterLivePollStops()
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.dash.get).not.toHaveBeenCalled()
        expect(mockApi.tasks.list).not.toHaveBeenCalled()
        expect(mockApi.dash.live).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
      }
    })

    it('只有轻量端点看到跑完（结束推送还没到）时补拉任务和整份仪表盘各一次', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: { plan_id: 't1', progress_text: '1 / 2' } })
        mockApi.dash.live.mockResolvedValue({ live_run: null, queued: 0 })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        await store.loadLiveRun()
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()

        store.refreshAfterLivePollStops()
        // 结束推送随后才到：和补刷新合并成一次
        wsSubscriptions.get('crawler.tasks')!({
          channel: 'crawler.tasks',
          type: 'task.updated',
          ts: Date.now() / 1000,
          data: { task: { id: 'run-9', plan_id: 't1', status: 'success', summary: {} } },
        })
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
      } finally {
        vi.useRealTimers()
      }
    })

    // 整份仪表盘自己看到的「正在抓取」也算：它算的是跑完前的数，轮询停下时没有推送也要补
    it('最近一次整份仪表盘看到正在抓取、之后只有轻量端点看到跑完时，没有推送也补拉', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: { plan_id: 't1', progress_text: '1 / 2' } })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        mockApi.dash.live.mockResolvedValue({ live_run: null, queued: 0 })
        await store.loadLiveRun()
        mockApi.dash.get.mockClear()
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: null })
        mockApi.tasks.list.mockClear()

        store.refreshAfterLivePollStops()
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
      } finally {
        vi.useRealTimers()
      }
    })

    // 任务列表没加载成功（没订阅推送）时收不到结束推送，照旧补一次
    it('没订阅推送时照旧补拉任务和整份仪表盘', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockRejectedValueOnce(new Error('network'))
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: null })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        expect(wsSubscriptions.has('crawler.tasks')).toBe(false)
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()

        store.refreshAfterLivePollStops()
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
      } finally {
        vi.useRealTimers()
      }
    })

    it('补刷新还在合并窗口里时离开任务页，不再发请求', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockRejectedValueOnce(new Error('network'))
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: null })
        const store = useCrawlerStore()
        await store.loadTasks()
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()

        store.refreshAfterLivePollStops()
        store.dispose()
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.tasks.list).not.toHaveBeenCalled()
        expect(mockApi.dash.get).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
      }
    })

    const runEnded = (planId: string) => ({
      channel: 'crawler.tasks',
      type: 'task.updated',
      ts: Date.now() / 1000,
      data: { task: { id: `run-${planId}`, plan_id: planId, status: 'success', summary: {} } },
    })

    // 手动运行跑完：结束推送先拉了整份仪表盘，立即运行的结果还在路上，任务页照样轮询轻量端点；
    // 结果回来轮询停下时，整份仪表盘已经是跑完后的状态
    it('结束推送拉过整份仪表盘后轻量端点才看到跑完，轮询停止后不再重复拉', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: null })
        mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 't1', progress_text: '1 / 2' }, queued: 0 })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadLiveRun()
        wsSubscriptions.get('crawler.tasks')!(runEnded('t1'))
        await vi.advanceTimersByTimeAsync(1_000)
        mockApi.dash.live.mockResolvedValue({ live_run: null, queued: 0 })
        await store.loadLiveRun()
        mockApi.tasks.list.mockClear()
        mockApi.dash.get.mockClear()

        store.refreshAfterLivePollStops()
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.dash.get).not.toHaveBeenCalled()
        expect(mockApi.tasks.list).not.toHaveBeenCalled()
      } finally {
        vi.useRealTimers()
      }
    })

    // 结束推送拉的整份仪表盘冷数据要几秒；那一份发出时 run 已经跑完，轮询在它回来前停下也不另拉
    it('结束推送拉的整份仪表盘还在路上时轮询停下，不再另拉一份', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 't1', progress_text: '1 / 2' }, queued: 0 })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadLiveRun()
        let release: () => void = () => {}
        const gate = new Promise<void>((resolve) => (release = resolve))
        mockApi.dash.get.mockClear()
        mockApi.dash.get.mockImplementation(async () => {
          await gate
          return { sections: [], daily: [], live_run: null }
        })
        wsSubscriptions.get('crawler.tasks')!(runEnded('t1'))
        await vi.advanceTimersByTimeAsync(1_000)
        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
        mockApi.dash.live.mockResolvedValue({ live_run: null, queued: 0 })
        await store.loadLiveRun()

        store.refreshAfterLivePollStops()
        await vi.advanceTimersByTimeAsync(1_000)
        release()
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
      } finally {
        vi.useRealTimers()
      }
    })

    // 整份仪表盘最后一次没拉成功（趋势卡报错，24 小时那份倒是拉到了），页面上还是旧的：轮询停下时照样补
    it('最近一次整份仪表盘失败时，轮询停止后照样补拉', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: null })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        mockApi.dash.get.mockImplementation(async (range: string) => {
          if (range !== 'day') throw new Error('502')
          return { sections: [], daily: [], live_run: null }
        })
        await store.loadDashboard()
        expect(store.dash.error).not.toBeNull()
        mockApi.dash.get.mockClear()
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: null })
        mockApi.tasks.list.mockClear()

        store.refreshAfterLivePollStops()
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
      } finally {
        vi.useRealTimers()
      }
    })

    // 只有 range=day 那份失败：24 小时入库和节律钟还是旧的，同样补
    it('最近一次只有 24 小时那份失败时，轮询停止后照样补拉', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([])
        mockApi.dash.get.mockImplementation(async (range: string) => {
          if (range === 'day') throw new Error('502')
          return { sections: [], daily: [], live_run: null }
        })
        const store = useCrawlerStore()
        await store.loadTasks()
        await store.loadDashboard()
        expect(store.dash.error).toBeNull()
        mockApi.dash.get.mockClear()
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: null })
        mockApi.tasks.list.mockClear()

        store.refreshAfterLivePollStops()
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
      } finally {
        vi.useRealTimers()
      }
    })

    // 整份仪表盘的「正在抓取」可能是这个 run 开始前算的：回来写成没有正在抓取、轮询随之停下时，
    // 轻量端点在它路上看到过正在抓取，照样补一次
    it('整份仪表盘在路上时轻量端点看到正在抓取，它回来后轮询停止照样补拉', async () => {
      vi.useFakeTimers()
      try {
        mockApi.tasks.list.mockResolvedValue([])
        const store = useCrawlerStore()
        await store.loadTasks()
        let release: () => void = () => {}
        const gate = new Promise<void>((resolve) => (release = resolve))
        mockApi.dash.get.mockImplementation(async () => {
          await gate
          return { sections: [], daily: [], live_run: null }
        })
        const full = store.loadDashboard()
        mockApi.dash.live.mockResolvedValue({ live_run: { plan_id: 't1', progress_text: '0 / 1' }, queued: 0 })
        await store.loadLiveRun()
        release()
        await full
        mockApi.dash.get.mockClear()
        mockApi.dash.get.mockResolvedValue({ sections: [], daily: [], live_run: null })
        mockApi.tasks.list.mockClear()

        store.refreshAfterLivePollStops()
        await vi.advanceTimersByTimeAsync(1_000)

        expect(mockApi.tasks.list).toHaveBeenCalledTimes(1)
        expect(mockApi.dash.get).toHaveBeenCalledTimes(2)
      } finally {
        vi.useRealTimers()
      }
    })
  })

  describe('tasks pagination', () => {
    function makeTasks(n: number) {
      return Array.from({ length: n }, (_, i) => ({
        id: `t${i}`,
        name: `Task${i}`,
        enabled: true,
        sources: ['sht'],
        sections: [],
        freq: 'daily',
      }))
    }

    it('pagedTasks 仅返回当前页的一页量', () => {
      const store = useCrawlerStore()
      store.tasks.items = makeTasks(60) as any // eslint-disable-line @typescript-eslint/no-explicit-any
      expect(store.tasks.page).toBe(1)
      expect(store.pagedTasks).toHaveLength(store.tasks.pageSize)
      expect(store.pagedTasks[0].id).toBe('t0')
    })

    it('setTasksPage 切到第二页返回下一段', () => {
      const store = useCrawlerStore()
      store.tasks.items = makeTasks(60) as any // eslint-disable-line @typescript-eslint/no-explicit-any
      const size = store.tasks.pageSize
      store.setTasksPage(2)
      expect(store.tasks.page).toBe(2)
      expect(store.pagedTasks[0].id).toBe(`t${size}`)
    })

    it('tasksTotalPages 随过滤后的总数计算', () => {
      const store = useCrawlerStore()
      store.tasks.items = makeTasks(60) as any // eslint-disable-line @typescript-eslint/no-explicit-any
      const size = store.tasks.pageSize
      expect(store.tasksTotalPages).toBe(Math.ceil(60 / size))
    })

    it('setTasksPage 越界被夹紧到合法范围', () => {
      const store = useCrawlerStore()
      store.tasks.items = makeTasks(30) as any // eslint-disable-line @typescript-eslint/no-explicit-any
      store.setTasksPage(999)
      expect(store.tasks.page).toBe(store.tasksTotalPages)
      store.setTasksPage(-5)
      expect(store.tasks.page).toBe(1)
    })

    it('搜索改变后回到第一页，避免停在空页', () => {
      const store = useCrawlerStore()
      store.tasks.items = makeTasks(60) as any // eslint-disable-line @typescript-eslint/no-explicit-any
      store.setTasksPage(3)
      store.setTasksSearch('Task1')
      expect(store.tasks.page).toBe(1)
    })
  })

  describe('wall server-side filters + pagination', () => {
    it('emby 筛选走服务端：回到第 1 页并带 emby 参数重新拉取', async () => {
      const store = useCrawlerStore()
      mockApi.posters.list.mockClear()
      store.wall.page = 3
      store.setWallFilter('emby', 'in')
      await flushPromises()
      expect(store.wall.page).toBe(1)
      expect(mockApi.posters.list).toHaveBeenLastCalledWith(
        expect.objectContaining({ emby: 'in', offset: 0, limit: 28 }),
        { signal: expect.any(AbortSignal) },
      )
    })

    it('每页 28 张：1400 宽 7 列正好 4 行', () => {
      const store = useCrawlerStore()
      expect(store.wall.pageSize).toBe(28)
    })

    it('section 筛选走服务端：带 section 参数重新拉取', async () => {
      const store = useCrawlerStore()
      mockApi.posters.list.mockClear()
      store.setWallFilter('section', '亚洲有码')
      await flushPromises()
      expect(mockApi.posters.list).toHaveBeenLastCalledWith(
        expect.objectContaining({ section: '亚洲有码', offset: 0 }),
        { signal: expect.any(AbortSignal) },
      )
    })

    it('搜索走服务端：带 q 参数重新拉取', async () => {
      const store = useCrawlerStore()
      mockApi.posters.list.mockClear()
      store.setWallFilter('query', 'ssis-001')
      await flushPromises()
      expect(mockApi.posters.list).toHaveBeenLastCalledWith(
        expect.objectContaining({ q: 'ssis-001', offset: 0 }),
        { signal: expect.any(AbortSignal) },
      )
    })

    it('翻页走服务端：按 offset 取对应页', async () => {
      const store = useCrawlerStore()
      mockApi.posters.list.mockResolvedValue({ items: [], total: 200, offset: 0, limit: 25 })
      await store.loadPosters()
      mockApi.posters.list.mockClear()
      store.setWallPage(3)
      await flushPromises()
      // 第 3 页 → offset=(3-1)*28=56
      expect(mockApi.posters.list).toHaveBeenLastCalledWith(
        expect.objectContaining({ offset: 56, limit: 28 }),
        { signal: expect.any(AbortSignal) },
      )
    })

    it('totalPages 由服务端 total 计算', async () => {
      const store = useCrawlerStore()
      mockApi.posters.list.mockResolvedValue({ items: [], total: 130, offset: 0, limit: 28 })
      await store.loadPosters()
      // ceil(130 / 28) = 5
      expect(store.totalPages).toBe(5)
    })

    it('exposes wallSections from the /posters/sections endpoint, sorted', () => {
      const store = useCrawlerStore()
      // 全库板块来自服务端（非当前页派生，非配置硬编码）；未拿到库存时按拼音序 ou<ya<zhong。
      store.wall.sections = ['中文字幕', '亚洲有码', '欧美无码']
      expect(store.wallSections).toEqual(['欧美无码', '亚洲有码', '中文字幕'])
    })

    it('拿到全库库存后板块按库存量降序，库存里没有的排在最后', async () => {
      mockApi.stats.sectionStock.mockResolvedValue([
        { name: '中文字幕', value: 49315 },
        { name: '亚洲有码', value: 147247 },
      ])
      const store = useCrawlerStore()
      store.wall.sections = ['中文字幕', '欧美无码', '亚洲有码']
      await store.loadSectionStock()
      expect(mockApi.stats.sectionStock).toHaveBeenCalledWith('all')
      expect(store.wallSections).toEqual(['亚洲有码', '中文字幕', '欧美无码'])
    })
  })

  describe('重设计：任务卡分页与仪表盘数据', () => {
    it('任务每页 24 个：3 列卡片网格的整数倍', () => {
      const store = useCrawlerStore()
      expect(store.tasks.pageSize).toBe(24)
    })

    it('趋势档位不是 day 时，额外拉一份 range=day 供 24 小时入库与节律钟', async () => {
      mockApi.dash.get.mockImplementation(async (range: string) => ({
        range,
        daily: [{ date: range, total: 1 }],
        sections: [],
      }))
      const store = useCrawlerStore()
      await store.loadDashboard()
      expect(mockApi.dash.get).toHaveBeenCalledWith('month')
      expect(mockApi.dash.get).toHaveBeenCalledWith('day')
      expect(store.dash.data?.range).toBe('month')
      expect(store.dash.day?.range).toBe('day')
    })

    it('趋势档位就是 day 时只请求一次，day 与 data 共用', async () => {
      mockApi.dash.get.mockImplementation(async (range: string) => ({ range, daily: [], sections: [] }))
      const store = useCrawlerStore()
      store.dash.range = 'day'
      await store.loadDashboard()
      expect(mockApi.dash.get).toHaveBeenCalledTimes(1)
      expect(store.dash.day).toEqual(store.dash.data)
    })

    it('day 请求失败不影响趋势数据，也不报错', async () => {
      mockApi.dash.get.mockImplementation(async (range: string) => {
        if (range === 'day') throw new Error('day down')
        return { range, daily: [], sections: [] }
      })
      const store = useCrawlerStore()
      await store.loadDashboard()
      expect(store.dash.data?.range).toBe('month')
      expect(store.dash.day).toBeNull()
      expect(store.dash.error).toBeNull()
    })

    it('liveRun 优先取 day 数据里的 live_run，缺失时为 null', async () => {
      mockApi.dash.get.mockImplementation(async (range: string) => ({
        range,
        daily: [],
        sections: [],
        live_run: range === 'day' ? { plan_id: 'p1', plan_name: '无码区巡检', progress_pct: 58 } : null,
      }))
      const store = useCrawlerStore()
      expect(store.liveRun).toBeNull()
      await store.loadDashboard()
      expect(store.liveRun).toMatchObject({ plan_id: 'p1', progress_pct: 58 })
    })

    it('库存接口返回非数组（例如空对象）时按空列表处理', async () => {
      mockApi.stats.sectionStock.mockResolvedValue({})
      const store = useCrawlerStore()
      await store.loadDbStock()
      await store.loadSectionStock()
      expect(store.dash.dbStock).toEqual([])
      expect(store.wall.sectionStock).toEqual([])
    })
  })

  describe('external metadata refresh (Task 8)', () => {
    it('calls refresh endpoint and patches detail externalMeta', async () => {
      const store = useCrawlerStore()
      store.wall.detail = {
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/cover.jpg',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
        emby: false,
        externalMeta: { status: 'missing' },
      } as PosterDetail
      store.wall.detailOpen = true
      mockApi.posters.refreshExternalMeta.mockResolvedValue({
        externalMeta: { status: 'fresh', provider: 'javdb', studio: '片商' },
      })

      await store.refreshPosterExternalMeta('1')

      expect(mockApi.posters.refreshExternalMeta).toHaveBeenCalledWith('1', { force: true })
      expect(store.wall.detail?.externalMeta?.status).toBe('fresh')
      expect(store.wall.detail?.externalMeta?.studio).toBe('片商')
    })

    it('busts the cover proxy cache when refresh yields a portrait coverUrl', async () => {
      // 补全竖封后 cover 代理内容变了但 URL 不变（代理带 immutable 头），
      // 需给 detail.cover 追加稳定 cache-bust 参数，逼浏览器重取竖封，否则详情页仍显示旧横图。
      const store = useCrawlerStore()
      store.wall.detail = {
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/admin/crawler/api/posters/1/cover',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
        emby: false,
        externalMeta: { status: 'missing' },
      } as PosterDetail
      store.wall.detailOpen = true
      mockApi.posters.refreshExternalMeta.mockResolvedValue({
        externalMeta: {
          status: 'fresh',
          provider: 'javdb',
          coverUrl: 'https://jdb.example/portrait.jpg',
          fetchedAt: '2026-07-09T00:00:00Z',
        },
      })

      await store.refreshPosterExternalMeta('1')

      const cover = String(store.wall.detail?.cover ?? '')
      expect(cover.startsWith('/admin/crawler/api/posters/1/cover')).toBe(true)
      expect(cover).toContain('?')
      // 同一次补全结果内幂等：再次以相同 meta patch 不应叠加多个 query 段
      expect(cover.split('?').length).toBe(2)
    })

    it('does not touch cover when refresh yields no portrait coverUrl', async () => {
      const store = useCrawlerStore()
      store.wall.detail = {
        id: '1',
        tid: '1',
        title: 'SSIS-001',
        cover: '/admin/crawler/api/posters/1/cover',
        source: 'sht',
        status: 'new',
        ts: 1000,
        number: 'SSIS-001',
        emby: false,
        externalMeta: { status: 'missing' },
      } as PosterDetail
      store.wall.detailOpen = true
      mockApi.posters.refreshExternalMeta.mockResolvedValue({
        externalMeta: { status: 'fresh', provider: 'javdb' },
      })

      await store.refreshPosterExternalMeta('1')

      expect(store.wall.detail?.cover).toBe('/admin/crawler/api/posters/1/cover')
    })
  })

  describe('settings + searchProviders (P1-B)', () => {
    it('searchProviders falls back to defaults before settings load', () => {
      const store = useCrawlerStore()
      expect(store.searchProviders.length).toBeGreaterThan(1)
    })

    it('loadSettings stores settings and exposes normalized searchProviders', async () => {
      mockApi.settings.load.mockResolvedValue({
        searchProviders: [{ name: 'Only', url: 'https://only.test/%s' }],
      })
      const store = useCrawlerStore()
      await store.loadSettings()
      expect(mockApi.settings.load).toHaveBeenCalled()
      expect(store.searchProviders).toEqual([{ name: 'Only', url: 'https://only.test/%s' }])
    })

    it('normalizes providers coming back from the backend', async () => {
      mockApi.settings.load.mockResolvedValue({
        searchProviders: [
          { name: '  Trim  ', url: '  https://x.test/%s  ' },
          { name: 'Bad', url: 'no-placeholder' },
        ],
      })
      const store = useCrawlerStore()
      await store.loadSettings()
      expect(store.searchProviders).toEqual([{ name: 'Trim', url: 'https://x.test/%s' }])
    })

    it('treats a loaded empty array as an explicit clear (hide search links)', async () => {
      mockApi.settings.load.mockResolvedValue({ searchProviders: [] })
      const store = useCrawlerStore()
      await store.loadSettings()
      expect(store.searchProviders).toEqual([])
    })

    it('falls back to defaults when loadSettings fails', async () => {
      mockApi.settings.load.mockRejectedValue(new Error('boom'))
      const store = useCrawlerStore()
      await store.loadSettings()
      expect(store.searchProviders.length).toBeGreaterThan(1)
    })

    it('saveSettingsPatch sends the patch and applies the saved result immediately', async () => {
      mockApi.settings.save.mockResolvedValue({
        searchProviders: [{ name: 'Saved', url: 'https://saved.test/%s' }],
      })
      const store = useCrawlerStore()
      const res = await store.saveSettingsPatch({
        searchProviders: [{ name: 'Saved', url: 'https://saved.test/%s' }],
      })
      expect(res.ok).toBe(true)
      expect(mockApi.settings.save).toHaveBeenCalledWith({
        searchProviders: [{ name: 'Saved', url: 'https://saved.test/%s' }],
      })
      expect(store.searchProviders).toEqual([{ name: 'Saved', url: 'https://saved.test/%s' }])
    })

    it('applySettings updates the searchProviders computed for already-open detail views', () => {
      const store = useCrawlerStore()
      store.applySettings({ searchProviders: [{ name: 'Fresh', url: 'https://fresh.test/%s' }] })
      expect(store.searchProviders).toEqual([{ name: 'Fresh', url: 'https://fresh.test/%s' }])
    })

    it('saveSettingsPatch returns ok:false and keeps prior settings on failure', async () => {
      mockApi.settings.load.mockResolvedValue({
        searchProviders: [{ name: 'Kept', url: 'https://kept.test/%s' }],
      })
      const store = useCrawlerStore()
      await store.loadSettings()
      mockApi.settings.save.mockRejectedValue(new Error('save failed'))
      const res = await store.saveSettingsPatch({ searchProviders: [] })
      expect(res.ok).toBe(false)
      expect(store.searchProviders).toEqual([{ name: 'Kept', url: 'https://kept.test/%s' }])
    })
  })

  describe('dbSource 默认锁定 canonical', () => {
    it('默认 dash.dbSource 为 canonical sehuatang（不是旧 alias sht）', () => {
      const store = useCrawlerStore()
      expect(store.dash.dbSource).toBe('sehuatang')
    })

    it('loadDbStock 用 canonical source 调用 sectionStock', async () => {
      mockApi.stats.sectionStock.mockResolvedValue([])
      const store = useCrawlerStore()
      await store.loadDbStock()
      expect(mockApi.stats.sectionStock).toHaveBeenCalledWith('sehuatang')
    })
  })

  describe('顶栏「刷新」监听', () => {
    // 导入浮岛（App.vue 全局挂载）在每个登录后的页面都会建这个 store：建 store 时就注册的话，
    // 在仪表盘、配置页点顶栏「刷新」也会拉海报墙和任务列表，还会订阅任务推送
    it('只建 store 不注册，由海报墙 / 任务页挂载时注册', () => {
      const store = useCrawlerStore()
      expect(mockOnRefresh).not.toHaveBeenCalled()

      store.bindRefresh()
      store.bindRefresh()
      expect(mockOnRefresh).toHaveBeenCalledTimes(1)
    })

    it('离开页面（dispose）时注销，再次挂载时重新注册', () => {
      const off = vi.fn()
      mockOnRefresh.mockReturnValueOnce(off)
      const store = useCrawlerStore()
      store.bindRefresh()
      store.dispose()
      expect(off).toHaveBeenCalledTimes(1)

      store.bindRefresh()
      expect(mockOnRefresh).toHaveBeenCalledTimes(2)
    })
  })

  // 导入可观测性：终态不再瞬时消失 + 全局完成提示 + 起止计时。
  // 蓝本痛点：committing 完成后 dock 直接消失，用户很懵；跑动时信息太少。
  describe('import 可观测性（终态常驻 + 全局提示 + 计时）', () => {
    function importJob(over: Record<string, unknown> = {}) {
      return {
        job_id: 'job_1',
        import_id: 'imp_1',
        status: 'queued',
        phase: null,
        progress_rows: 0,
        total_rows: null,
        started_at: null,
        finished_at: null,
        result: null,
        error: null,
        ...over,
      }
    }

    // 驱动 apply 到 polling：preview 已 ready → submitImportApply → apply 返回 queued job。
    async function driveToApplyPolling(store: ReturnType<typeof useCrawlerStore>) {
      store.importState.preview = { import_id: 'imp_1' } as never
      store.importState.status = 'previewReady'
      mockApi.imports.apply.mockResolvedValueOnce(importJob({ status: 'queued' }))
      // 首个 pollOnce 返回 running，避免立即终态
      mockApi.imports.jobStatus.mockResolvedValue(
        importJob({ status: 'running', phase: 'committing' }),
      )
      await store.submitImportApply()
      await flushPromises()
    }

    beforeEach(() => {
      mockApi.imports.apply.mockReset()
      mockApi.imports.jobStatus.mockReset()
      mockApi.posters.clearCache.mockReset()
      mockApi.posters.list.mockResolvedValue({ items: [], total: 0, offset: 0, limit: 25 })
      mockToast.success.mockReset()
      mockToast.error.mockReset()
    })

    it('apply 成功进入 done 后 dock 仍展示（importActive 保持 true），不瞬时消失', async () => {
      vi.useFakeTimers()
      const store = useCrawlerStore()
      await driveToApplyPolling(store)

      mockApi.imports.jobStatus.mockResolvedValue(
        importJob({ status: 'succeeded', phase: 'done', result: { applied: true, insert_rows: 3, update_rows: 1, skip_rows: 2 } }),
      )
      await vi.advanceTimersByTimeAsync(2000)
      await flushPromises()

      expect(store.importState.status).toBe('done')
      // 关键回归：终态仍算 active，dock 不消失，用户能看到结果并手动关闭。
      expect(store.importActive).toBe(true)
      vi.useRealTimers()
    })

    it('apply done 触发全局成功 toast（不依赖停留在 WallPage）', async () => {
      vi.useFakeTimers()
      const store = useCrawlerStore()
      await driveToApplyPolling(store)

      mockApi.imports.jobStatus.mockResolvedValue(
        importJob({ status: 'succeeded', phase: 'done', result: { applied: true, insert_rows: 5, update_rows: 0, skip_rows: 0 } }),
      )
      await vi.advanceTimersByTimeAsync(2000)
      await flushPromises()

      expect(mockToast.success).toHaveBeenCalledTimes(1)
      vi.useRealTimers()
    })

    it('apply failed 触发全局错误 toast 且 dock 仍展示', async () => {
      vi.useFakeTimers()
      const store = useCrawlerStore()
      await driveToApplyPolling(store)

      mockApi.imports.jobStatus.mockResolvedValue(
        importJob({ status: 'failed', phase: 'failed', error: { code: 'IMPORT_BACKUP_FAILED', message: '备份失败' } }),
      )
      await vi.advanceTimersByTimeAsync(2000)
      await flushPromises()

      expect(store.importState.status).toBe('applyError')
      expect(store.importActive).toBe(true)
      expect(mockToast.error).toHaveBeenCalledTimes(1)
      vi.useRealTimers()
    })

    it('dismissImportDock 在终态收起 dock 并重置回 idle', async () => {
      vi.useFakeTimers()
      const store = useCrawlerStore()
      await driveToApplyPolling(store)
      mockApi.imports.jobStatus.mockResolvedValue(
        importJob({ status: 'succeeded', phase: 'done', result: { applied: true, insert_rows: 1 } }),
      )
      await vi.advanceTimersByTimeAsync(2000)
      await flushPromises()
      expect(store.importActive).toBe(true)

      store.dismissImportDock()
      expect(store.importActive).toBe(false)
      expect(store.importState.status).toBe('idle')
      vi.useRealTimers()
    })

    it('apply 提交时记录 startedAt，终态记录 endedAt，供 dock 显示已用时', async () => {
      vi.useFakeTimers()
      const store = useCrawlerStore()
      await driveToApplyPolling(store)
      expect(store.importState.startedAt).toBeTypeOf('number')
      expect(store.importState.endedAt).toBeNull()

      mockApi.imports.jobStatus.mockResolvedValue(
        importJob({ status: 'succeeded', phase: 'done', result: { applied: true, insert_rows: 1 } }),
      )
      await vi.advanceTimersByTimeAsync(2000)
      await flushPromises()

      expect(store.importState.endedAt).toBeTypeOf('number')
      vi.useRealTimers()
    })

    it('完成提示里的行数带千分位，与弹窗和浮岛一致', async () => {
      vi.useFakeTimers()
      const store = useCrawlerStore()
      await driveToApplyPolling(store)
      mockApi.imports.jobStatus.mockResolvedValue(
        importJob({ status: 'succeeded', phase: 'done', result: { applied: true, insert_rows: 8065, update_rows: 1234, skip_rows: 0 } }),
      )
      await vi.advanceTimersByTimeAsync(2000)
      await flushPromises()

      expect(mockToast.success).toHaveBeenCalledWith('数据导入完成：新增 8,065 · 更新 1,234')
      vi.useRealTimers()
    })

    // 写入中刷新页面：浮岛经 /import/jobs/active 接上同一个 job，「已用时」要从后端的开始时间接着走，不能消失
    it('刷新后接上进行中的写入 job 时，从 job.started_at 恢复计时起点', async () => {
      vi.useFakeTimers()
      vi.setSystemTime(new Date('2026-10-31T04:00:30Z'))
      const store = useCrawlerStore()
      mockApi.imports.active.mockResolvedValueOnce({
        active: true,
        job: importJob({ kind: 'apply', status: 'running', phase: 'committing', started_at: '2026-10-31T04:00:00+00:00' }),
      })
      mockApi.imports.jobStatus.mockResolvedValue(importJob({ kind: 'apply', status: 'running', phase: 'committing' }))

      await store.refreshActiveImport()
      await flushPromises()

      expect(store.importState.status).toBe('polling')
      expect(store.importState.startedAt).toBe(Date.parse('2026-10-31T04:00:00Z'))
      store.dismissImportDock()
      vi.useRealTimers()
    })

    it('接上的 job 开始时间缺失或晚于本机时间时，计时从现在起算，不出现负数', async () => {
      vi.useFakeTimers()
      vi.setSystemTime(new Date('2026-10-31T04:00:30Z'))
      const store = useCrawlerStore()
      mockApi.imports.jobStatus.mockResolvedValue(importJob({ kind: 'apply', status: 'running', phase: 'reading' }))

      for (const started_at of ['2026-10-31T04:01:00+00:00', null]) {
        mockApi.imports.active.mockResolvedValueOnce({ active: true, job: importJob({ kind: 'apply', status: 'running', phase: 'reading', started_at }) })
        await store.refreshActiveImport()
        await flushPromises()
        expect(store.importState.startedAt).toBe(Date.now())
        store.dismissImportDock()
      }
      vi.useRealTimers()
    })

    // 点确认后到 apply job 回来之前，弹窗进度不能沿用已完成的预检 job（会先显示 100% 再跳回 0%）
    it('提交写入时清掉预检 job，提交中不显示上一个 job 的进度', async () => {
      const store = useCrawlerStore()
      store.importState.preview = { import_id: 'imp_1' } as never
      store.importState.status = 'previewReady'
      store.importState.job = importJob({ kind: 'preview', status: 'succeeded', phase: 'done', progress_rows: 9, total_rows: 9 }) as never
      let release: (job: unknown) => void = () => {}
      mockApi.imports.apply.mockReturnValueOnce(new Promise((resolve) => (release = resolve)))

      const pending = store.submitImportApply()
      expect(store.importState.status).toBe('submitting')
      expect(store.importState.job).toBeNull()
      expect(store.importJobPct).toBeNull()

      mockApi.imports.jobStatus.mockResolvedValue(importJob({ status: 'running', phase: 'reading' }))
      release(importJob({ status: 'queued' }))
      await pending
      await flushPromises()
      expect(store.importState.status).toBe('polling')
      store.dismissImportDock()
    })
  })
})

describe('海报墙：筛选还原、过期请求、详情切换', () => {
  const poster = (id: string) => ({
    id,
    title: id,
    cover: '',
    source: 's',
    status: 'new',
    ts: 1,
    tags: [],
  })

  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    resetWsMock()
    mockApi.posters.detail.mockImplementation(async (id: string) => poster(id))
    mockApi.posters.list.mockImplementation(async (query: { offset: number; limit: number }) => {
      const start = query.offset
      const items = Array.from({ length: 2 }, (_, i) => poster(`p${start + i}`))
      return { items, total: 4, offset: start, limit: query.limit }
    })
  })

  async function loadedStore() {
    const store = useCrawlerStore()
    store.wall.pageSize = 2
    await store.loadPosters()
    return store
  }

  it('hydrateWall 还原筛选和页码，不发请求', () => {
    const store = useCrawlerStore()
    store.hydrateWall({ query: 'abc', section: 'S', time: '7d', emby: 'in', page: 3 })
    expect(store.wall.filters).toEqual({ query: 'abc', section: 'S', time: '7d', emby: 'in' })
    expect(store.wall.page).toBe(3)
    expect(mockApi.posters.list).not.toHaveBeenCalled()
  })

  it('页码超过总页数时退到最后一页重新取', async () => {
    const store = useCrawlerStore()
    store.wall.pageSize = 2
    store.hydrateWall({ query: '', section: '', time: 'all', emby: 'all', page: 99 })
    mockApi.posters.list.mockImplementation(async (query: { offset: number; limit: number }) => ({
      items: query.offset >= 4 ? [] : [poster(`p${query.offset}`)],
      total: 4,
      offset: query.offset,
      limit: query.limit,
    }))
    await store.loadPosters()
    await flushPromises()
    expect(store.wall.page).toBe(2)
    expect(store.wall.posters.map((p) => p.id)).toEqual(['p2'])
  })

  it('新请求取消上一条还在路上的列表请求', async () => {
    const store = useCrawlerStore()
    const signals: AbortSignal[] = []
    mockApi.posters.list.mockImplementation(
      async (query: { limit: number }, opts?: { signal?: AbortSignal }) => {
        if (opts?.signal) signals.push(opts.signal)
        return { items: [], total: 0, offset: 0, limit: query.limit }
      },
    )
    void store.loadPosters()
    void store.loadPosters()
    await flushPromises()
    expect(signals).toHaveLength(2)
    expect(signals[0].aborted).toBe(true)
    expect(signals[1].aborted).toBe(false)
  })

  it('刚被取消的请求不把页面留在错误或加载状态', async () => {
    const store = useCrawlerStore()
    mockApi.posters.list.mockImplementationOnce(
      (_q: unknown, opts: { signal: AbortSignal }) =>
        new Promise((_resolve, reject) => {
          opts.signal.addEventListener('abort', () => reject(new MockAbortError('aborted')))
        }),
    )
    const first = store.loadPosters()
    const second = store.loadPosters()
    await Promise.all([first, second])
    expect(store.wall.error).toBeNull()
    expect(store.wall.loading).toBe(false)
    expect(store.wall.posters).toHaveLength(2)
  })

  it('stepPosterDetail 在同一页内前后切换', async () => {
    const store = await loadedStore()
    await store.openPosterDetail('p0')
    expect(store.canStepDetail(-1)).toBe(false)
    expect(store.canStepDetail(1)).toBe(true)
    await store.stepPosterDetail(1)
    expect(store.wall.detail?.id).toBe('p1')
    expect(store.wall.page).toBe(1)
  })

  it('stepPosterDetail 到页尾翻到下一页第一张，到页首翻回上一页最后一张', async () => {
    const store = await loadedStore()
    await store.openPosterDetail('p1')
    await store.stepPosterDetail(1)
    expect(store.wall.page).toBe(2)
    expect(store.wall.detail?.id).toBe('p2')
    await store.stepPosterDetail(-1)
    expect(store.wall.page).toBe(1)
    expect(store.wall.detail?.id).toBe('p1')
  })

  it('最后一页最后一张不能再往后', async () => {
    const store = await loadedStore()
    store.setWallPage(2)
    await flushPromises()
    await store.openPosterDetail('p3')
    expect(store.canStepDetail(1)).toBe(false)
    await store.stepPosterDetail(1)
    expect(store.wall.detail?.id).toBe('p3')
    expect(store.wall.page).toBe(2)
  })

  it('详情换了最优版本（detail.id 变了）也按打开时的海报定位', async () => {
    const store = await loadedStore()
    mockApi.posters.detail.mockImplementationOnce(async () => poster('best-version'))
    await store.openPosterDetail('p0')
    expect(store.wall.detail?.id).toBe('best-version')
    expect(store.canStepDetail(1)).toBe(true)
    await store.stepPosterDetail(1)
    expect(store.wall.detail?.id).toBe('p1')
  })
})
