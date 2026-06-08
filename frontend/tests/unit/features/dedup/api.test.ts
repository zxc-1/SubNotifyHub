import { describe, expect, it, vi } from 'vitest'
import { createApp } from 'vue'
import type { ApiClient } from '@/api/client'
import { ApiError } from '@/api/errors'
import { API_KEY } from '@/composables/useApi'
import { useDedupApi } from '@/features/dedup/api'

function withApiClient<T>(api: Partial<ApiClient>, fn: () => T): T {
  const app = createApp({})
  app.provide(API_KEY, api as ApiClient)
  return app.runWithContext(fn)
}

describe('useDedupApi', () => {
  it('scan.start 归一默认参数并解开 success envelope', async () => {
    const post = vi.fn().mockResolvedValue({
      success: true,
      data: { task_id: 'scan-1', status: 'running', target: 'all' },
    })
    const dedupApi = withApiClient({ post }, () => useDedupApi())

    const result = await dedupApi.scan.start({})

    expect(post).toHaveBeenCalledWith('/admin/api/dedup/scan/start', {
      target: 'all',
      video_only: true,
      recursive: true,
      path_filter: null,
      scope_cid: null,
      emby_library: null,
    })
    expect(result.task_id).toBe('scan-1')
  })

  it('groups.list 归一后端字段名和 representative_title', async () => {
    const get = vi.fn().mockResolvedValue({
      success: true,
      data: {
        groups: [
          {
            group_id: 'g1',
            file_count: 2,
            total_size: 100,
            reclaimable_size: 40,
            media_title: '片名',
          },
        ],
        total_count: 1,
        page: 2,
        page_size: 10,
      },
    })
    const dedupApi = withApiClient({ get }, () => useDedupApi())

    const result = await dedupApi.groups.list({ page: 2, page_size: 10, media_type: 'movie' })

    expect(get).toHaveBeenCalledWith(
      '/admin/api/dedup/groups',
      {
        page: 2,
        page_size: 10,
        media_type: 'movie',
      },
      undefined,
    )
    expect(result).toEqual({
      items: [
        {
          group_id: 'g1',
          file_count: 2,
          total_size: 100,
          reclaimable_size: 40,
          media_title: '片名',
          representative_title: '片名',
        },
      ],
      total: 1,
      page: 2,
      page_size: 10,
    })
  })

  it('error envelope 转为 ApiError 并保留 code/details', async () => {
    const get = vi.fn().mockResolvedValue({
      success: false,
      error: { code: 'DEDUP_FAILED', message: '扫描失败', details: { task_id: 'scan-1' } },
    })
    const dedupApi = withApiClient({ get }, () => useDedupApi())

    await expect(dedupApi.scan.active()).rejects.toMatchObject({
      name: 'ApiError',
      message: '扫描失败',
      code: 'DEDUP_FAILED',
      details: { task_id: 'scan-1' },
    } satisfies Partial<ApiError>)
  })
})
