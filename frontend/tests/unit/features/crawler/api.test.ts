import { describe, expect, it, vi } from 'vitest'
import { createApp } from 'vue'
import type { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useCrawlerApi } from '@/features/crawler/api'

function withApiClient<T>(api: Partial<ApiClient>, fn: () => T): T {
  const app = createApp({})
  app.provide(API_KEY, api as ApiClient)
  return app.runWithContext(fn)
}

describe('useCrawlerApi', () => {
  it('posters.list uses short frontend cache to avoid refetching wall data on every entry', async () => {
    const get = vi.fn().mockResolvedValue({ success: true, data: [] })
    const crawlerApi = withApiClient({ get, post: vi.fn() }, () => useCrawlerApi())

    await crawlerApi.posters.list()

    expect(get).toHaveBeenCalledWith('/admin/crawler/api/posters', undefined, { cacheMs: 5 * 60 * 1000 })
  })
})
