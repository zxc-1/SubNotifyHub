// Dashboard store 单元测试
// 重点覆盖 WebSocket 事件触发刷新必须绕过 GET cache。

import { describe, it, expect, vi, beforeEach } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import type { ChartRange } from '@/features/dashboard/api'

type WSHandler = (evt: {
  channel: string
  type: string
  data: Record<string, unknown>
  ts: number
}) => void

const mockApi = {
  fetchStats: vi.fn(),
  fetchServices: vi.fn(),
  fetchHotlist: vi.fn(),
  fetchRecent: vi.fn(),
  fetchChart: vi.fn(),
  fetchHome: vi.fn(),
  clearCache: vi.fn(),
}
const mockMarkSynced = vi.fn()
const mockOnRefresh = vi.fn<(fn: () => void) => () => void>(() => vi.fn())
let wsSubscriptions: Map<string, WSHandler>

vi.mock('@/features/dashboard/api', () => ({
  useDashboardApi: () => mockApi,
}))

vi.mock('@/stores/app', () => ({
  useAppStore: () => ({
    markSynced: mockMarkSynced,
    onRefresh: mockOnRefresh,
  }),
}))

vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: { connected: true, degraded: false },
    subscribe: (channel: string, handler: WSHandler) => {
      wsSubscriptions.set(channel, handler)
      return () => wsSubscriptions.delete(channel)
    },
    unsubscribe: vi.fn(),
    onDegradedChange: vi.fn(),
  }),
}))

function envelope<T>(data: T) {
  return { data, partial: false, degradedComponents: [], timestamp: null, traceId: null }
}

function resetApiMocks(): void {
  mockApi.fetchStats.mockResolvedValue(
    envelope({
      media_total: 1,
      weekly_additions: 0,
      hotlist_count: 0,
      active_lists: 0,
      pending_count: 0,
    }),
  )
  mockApi.fetchServices.mockResolvedValue(
    envelope({
      emby: { status: 'online' },
      telegram: { status: 'online' },
      cloud115: { status: 'online' },
      mediahelp: { status: 'online' },
      updated_at: null,
    }),
  )
  mockApi.fetchHotlist.mockResolvedValue(envelope({ subscriptions: [], total_count: 0 }))
  mockApi.fetchRecent.mockResolvedValue(envelope({ ok: true, source: 'none', items: [] }))
  mockApi.fetchChart.mockImplementation((range: ChartRange = 'week') =>
    Promise.resolve(envelope({ labels: [], values: [], range, total: 0 })),
  )
  mockApi.fetchHome.mockResolvedValue(
    envelope({
      featured_pick: { name: '', desc: '' },
      upcoming_items: [],
      watching_items: [],
      push_items: [],
      poster_wall_urls: [],
    }),
  )
}

describe('useDashboardStore', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    wsSubscriptions = new Map()
    mockOnRefresh.mockReturnValue(vi.fn())
    resetApiMocks()
  })

  it('WebSocket 事件刷新 stats/recent 时强制 refresh，避免命中 5 分钟缓存', async () => {
    const { useDashboardStore } = await import('@/features/dashboard/store')
    const store = useDashboardStore()
    await store.loadAll()

    wsSubscriptions.get('rapid.tasks')?.({
      channel: 'rapid.tasks',
      type: 'task.updated',
      data: {},
      ts: 1,
    })

    await vi.waitFor(() => {
      expect(mockApi.fetchStats).toHaveBeenLastCalledWith({ refresh: true })
      expect(mockApi.fetchRecent).toHaveBeenLastCalledWith(12, { refresh: true })
    })
  })

  it('Hotlist WebSocket 事件强制刷新；health 事件直接更新 services，避免 HTTP 自激循环', async () => {
    const { useDashboardStore } = await import('@/features/dashboard/store')
    const store = useDashboardStore()
    await store.loadAll()
    const serviceCallsAfterLoad = mockApi.fetchServices.mock.calls.length

    wsSubscriptions.get('hotlist.snapshots')?.({
      channel: 'hotlist.snapshots',
      type: 'snapshot.updated',
      data: {},
      ts: 1,
    })
    wsSubscriptions.get('dashboard.health')?.({
      channel: 'dashboard.health',
      type: 'health.updated',
      data: {
        updated_at: '2026-06-27T14:25:00Z',
        services: {
          emby: { configured: true, ok: true, status: 'ok', latency_ms: 42 },
          telegram: { configured: true, ok: false, status: 'fail', error: 'no_response' },
          cloud115: { configured: false, ok: false, status: 'not_configured' },
          mediahelp: { configured: true, ok: true, status: 'ok', latency_ms: 21 },
        },
      },
      ts: 2,
    })

    await vi.waitFor(() => {
      expect(mockApi.fetchHotlist).toHaveBeenLastCalledWith({ refresh: true })
      expect(store.services.data?.emby.status).toBe('online')
      expect(store.services.data?.emby.detail).toBe('OK 42ms')
      expect(store.services.data?.telegram.status).toBe('offline')
      expect(store.services.data?.telegram.detail).toBe('no_response')
      expect(store.services.data?.cloud115.status).toBe('offline')
      expect(store.services.data?.cloud115.detail).toBe('未配置')
      expect(store.services.data?.updated_at).toBe('2026-06-27T14:25:00Z')
    })
    expect(mockApi.fetchServices).toHaveBeenCalledTimes(serviceCallsAfterLoad)
  })

  it('保留 dashboard section 的 partial/degraded/traceId 元数据', async () => {
    mockApi.fetchStats.mockResolvedValueOnce({
      data: {
        media_total: 2,
        weekly_additions: 0,
        hotlist_count: 0,
        active_lists: 0,
        pending_count: 0,
      },
      partial: true,
      degradedComponents: ['dashboard_health.state'],
      timestamp: '2026-06-06T00:00:00Z',
      traceId: 'trace-dashboard',
    })
    const { useDashboardStore } = await import('@/features/dashboard/store')
    const store = useDashboardStore()

    await store.refreshStats()

    expect(store.stats.partial).toBe(true)
    expect(store.stats.degradedComponents).toEqual(['dashboard_health.state'])
    expect(store.stats.traceId).toBe('trace-dashboard')
  })
})
