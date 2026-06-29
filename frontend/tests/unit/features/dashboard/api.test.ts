import { describe, expect, it, vi } from 'vitest'
import { createApp } from 'vue'
import type { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useDashboardApi } from '@/features/dashboard/api'

function withApiClient<T>(api: Partial<ApiClient>, fn: () => T): T {
  const app = createApp({})
  app.provide(API_KEY, api as ApiClient)
  return app.runWithContext(fn)
}

describe('useDashboardApi', () => {
  it('fetchStats 保留 envelope meta 并向 ApiClient 传递缓存/刷新选项', async () => {
    const getEnvelope = vi.fn().mockResolvedValue({
      success: true,
      data: {
        media_total: 7,
        weekly_additions: 1,
        hotlist_count: 2,
        active_lists: 3,
        pending_count: 4,
      },
      timestamp: '2026-06-06T00:00:00Z',
      partial: true,
      degraded_components: ['dashboard_health.state'],
      trace_id: 'trace-dashboard',
    })
    const dashApi = withApiClient({ getEnvelope, clearCache: vi.fn() }, () => useDashboardApi())

    const result = await dashApi.fetchStats({ refresh: true })

    expect(getEnvelope).toHaveBeenCalledWith('/admin/api/dashboard/stats', undefined, {
      cacheMs: 5 * 60 * 1000,
      noCache: true,
    })
    expect(result.data.media_total).toBe(7)
    expect(result.timestamp).toBe('2026-06-06T00:00:00Z')
    expect(result.partial).toBe(true)
    expect(result.degradedComponents).toEqual(['dashboard_health.state'])
    expect(result.traceId).toBe('trace-dashboard')
  })

  it('fetchRecent 透传 limit 参数并保留空 meta 默认值', async () => {
    const getEnvelope = vi.fn().mockResolvedValue({
      success: true,
      data: { ok: true, source: 'none', items: [] },
    })
    const dashApi = withApiClient({ getEnvelope, clearCache: vi.fn() }, () => useDashboardApi())

    const result = await dashApi.fetchRecent(5)

    expect(getEnvelope).toHaveBeenCalledWith(
      '/admin/api/dashboard/recent',
      { limit: 5 },
      { cacheMs: 5 * 60 * 1000, noCache: false },
    )
    expect(result.timestamp).toBeNull()
    expect(result.partial).toBe(false)
    expect(result.degradedComponents).toEqual([])
    expect(result.traceId).toBeNull()
  })

  it('fetchServices 默认不使用 5 分钟前端缓存，手动刷新只追加 refresh 参数', async () => {
    const getEnvelope = vi.fn().mockResolvedValue({
      success: true,
      data: {
        emby: { status: 'online' },
        telegram: { status: 'online' },
        cloud115: { status: 'online' },
        mediahelp: { status: 'online' },
        updated_at: null,
      },
    })
    const dashApi = withApiClient({ getEnvelope, clearCache: vi.fn() }, () => useDashboardApi())

    await dashApi.fetchServices()
    await dashApi.fetchServices({ refresh: true })

    expect(getEnvelope).toHaveBeenNthCalledWith(
      1,
      '/admin/api/dashboard/services',
      undefined,
      undefined,
    )
    expect(getEnvelope).toHaveBeenNthCalledWith(
      2,
      '/admin/api/dashboard/services',
      { refresh: 1 },
      { noCache: true },
    )
  })
})
