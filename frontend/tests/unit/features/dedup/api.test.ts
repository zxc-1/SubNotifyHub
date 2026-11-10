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

  it('scan.active 归一 has_active 和后端计数字段，恢复活动扫描', async () => {
    const get = vi.fn().mockResolvedValue({
      success: true,
      data: {
        has_active: true,
        task_id: 'scan-1',
        status: 'running',
        total_count: 100,
        scanned_count: 20,
        duplicate_groups: 3,
        current_path: '/media/a.strm',
      },
    })
    const dedupApi = withApiClient({ get }, () => useDedupApi())

    const result = await dedupApi.scan.active()

    expect(get).toHaveBeenCalledWith('/admin/api/dedup/scan/active', undefined, undefined)
    expect(result).toEqual({
      active: true,
      task_id: 'scan-1',
      status: {
        task_id: 'scan-1',
        status: 'running',
        total: 100,
        scanned: 20,
        found_groups: 3,
        current_path: '/media/a.strm',
      },
    })
  })

  it('scan.status 归一后端计数字段，轮询时进度数字持续更新', async () => {
    const get = vi.fn().mockResolvedValue({
      success: true,
      data: {
        task_id: 'scan-1',
        status: 'pending',
        total_count: 0,
        scanned_count: 42_200,
        duplicate_groups: 8,
      },
    })
    const dedupApi = withApiClient({ get }, () => useDedupApi())

    const result = await dedupApi.scan.status('scan-1')

    expect(result).toMatchObject({
      task_id: 'scan-1',
      status: 'pending',
      total: 0,
      scanned: 42_200,
      found_groups: 8,
    })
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
        task_id: 'scan-from-response',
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
          files: [],
        },
      ],
      total: 1,
      page: 2,
      page_size: 10,
      task_id: 'scan-from-response',
      snapshot_summary: null,
    })
  })

  it('groups.list 的版本文件与详情同样归一 title（STRM 取 MediaHelp URL 里的 fileName）', async () => {
    const strmName = 'https://mh.example/play?fileName=Dune.2021.2160p.WEB-DL.mkv&token=x'
    const get = vi.fn().mockResolvedValue({
      success: true,
      data: {
        groups: [
          {
            group_id: 'g1',
            file_count: 2,
            total_size: 100,
            reclaimable_size: 40,
            media_title: 'Dune',
            files: [
              { file_id: 'a', path: '/m/Dune.2021.1080p.mkv', name: 'Dune.2021.1080p.mkv', size: 60 },
              { file_id: 'b', path: '/m/Dune.strm', name: strmName, size: 40 },
            ],
          },
        ],
        total_count: 1,
      },
    })
    const dedupApi = withApiClient({ get }, () => useDedupApi())

    const [group] = (await dedupApi.groups.list({})).items

    expect(group.files?.map((f) => f.title)).toEqual(['Dune.2021.1080p', 'Dune.2021.2160p.WEB-DL'])
  })

  it('groups.list 把 sort=field:dir 拆成后端认的 sort_by / sort_order', async () => {
    // 后端 GET /groups 只读 sort_by + sort_order（services/dedup/api/groups.py），
    // 原样发 sort=field:dir 会被忽略，所有排序选项都退化成默认的可释空间降序。
    const get = vi.fn().mockResolvedValue({ success: true, data: { groups: [], total_count: 0 } })
    const dedupApi = withApiClient({ get }, () => useDedupApi())

    await dedupApi.groups.list({ page: 1, page_size: 20, sort: 'file_count:desc' })
    await dedupApi.groups.list({ page: 1, page_size: 20, sort: 'reclaimable_size:asc' })

    expect(get).toHaveBeenNthCalledWith(
      1,
      '/admin/api/dedup/groups',
      { page: 1, page_size: 20, sort_by: 'file_count', sort_order: 'desc' },
      undefined,
    )
    expect(get).toHaveBeenNthCalledWith(
      2,
      '/admin/api/dedup/groups',
      { page: 1, page_size: 20, sort_by: 'reclaimable_size', sort_order: 'asc' },
      undefined,
    )
  })

  it('groups.list 解码 MediaHelp shareVideoPlayUrl 的 fileName 作为可读标题', async () => {
    const get = vi.fn().mockResolvedValue({
      success: true,
      data: {
        groups: [
          {
            group_id: 'g1',
            file_count: 2,
            total_size: 100,
            reclaimable_size: 40,
            media_title:
              'shareVideoPlayUrl?shareCode=swz6gml3fwo&fileId=2783753637317312296&fileName=%E7%BD%97%E5%B0%8F%E9%BB%91%E6%88%98%E8%AE%B0%20%282019%29%20-%201080p',
          },
        ],
        total_count: 1,
        page: 1,
        page_size: 50,
      },
    })
    const dedupApi = withApiClient({ get }, () => useDedupApi())

    const result = await dedupApi.groups.list({ page: 1, page_size: 50 })

    expect(result.items[0].representative_title).toBe('罗小黑战记 (2019) - 1080p')
  })

  it('groups.detail 解码详情标题和文件名里的 MediaHelp fileName', async () => {
    const get = vi.fn().mockResolvedValue({
      success: true,
      data: {
        group_id: 'g1',
        file_count: 2,
        total_size: 100,
        reclaimable_size: 40,
        media_title:
          'shareVideoPlayUrl?shareCode=swz6gml3fwo&fileId=2783753637317312296&fileName=%E7%BD%97%E5%B0%8F%E9%BB%91%E6%88%98%E8%AE%B0%20%282019%29%20-%201080p',
        files: [
          {
            file_id: 'f1',
            path: 'https://mh.dalax.de/shareVideoPlayUrl?shareCode=swz6gml3fwo&fileName=%E7%BD%97%E5%B0%8F%E9%BB%91%E6%88%98%E8%AE%B0%20%282019%29%20-%201080p',
            name: 'shareVideoPlayUrl?shareCode=swz6gml3fwo&fileName=%E7%BD%97%E5%B0%8F%E9%BB%91%E6%88%98%E8%AE%B0%20%282019%29%20-%201080p',
            size: 100,
          },
        ],
      },
    })
    const dedupApi = withApiClient({ get }, () => useDedupApi())

    const result = await dedupApi.groups.detail('g1')

    expect(result.representative_title).toBe('罗小黑战记 (2019) - 1080p')
    expect(result.files[0].title).toBe('罗小黑战记 (2019) - 1080p')
  })

  it('groups.list/detail 透传 task_id，避免列表与详情落到不同扫描快照', async () => {
    const get = vi
      .fn()
      .mockResolvedValueOnce({
        success: true,
        data: {
          groups: [],
          total_count: 0,
          page: 1,
          page_size: 50,
        },
      })
      .mockResolvedValueOnce({
        success: true,
        data: {
          group_id: 'g1',
          file_count: 2,
          total_size: 100,
          reclaimable_size: 40,
          media_title: '片名',
          files: [],
        },
      })
    const dedupApi = withApiClient({ get }, () => useDedupApi())

    await dedupApi.groups.list({ page: 1, page_size: 50, task_id: 'scan-1' })
    await dedupApi.groups.detail('g1', 'scan-1')

    expect(get).toHaveBeenNthCalledWith(
      1,
      '/admin/api/dedup/groups',
      {
        page: 1,
        page_size: 50,
        task_id: 'scan-1',
      },
      undefined,
    )
    expect(get).toHaveBeenNthCalledWith(
      2,
      '/admin/api/dedup/groups/g1',
      {
        task_id: 'scan-1',
      },
      undefined,
    )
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

  it('clean.preview/execute 使用冻结计划合同，而不是把 file_ids 直接发给 execute', async () => {
    const post = vi
      .fn()
      .mockResolvedValueOnce({
        success: true,
        data: { plan_id: 'plan-1', items: [], summary: { allowed: 1 } },
      })
      .mockResolvedValueOnce({
        success: true,
        data: { plan_id: 'plan-1', status: 'completed', items: [] },
      })
    const dedupApi = withApiClient({ post }, () => useDedupApi())

    const plan = await dedupApi.clean.preview({
      file_ids: ['file-1'],
      action: 'trash',
      task_id: 'scan-1',
    })
    const result = await dedupApi.clean.execute({ plan_id: plan.plan_id })

    expect(post).toHaveBeenNthCalledWith(1, '/admin/api/dedup/clean/preview', {
      file_ids: ['file-1'],
      action: 'trash',
      local_action: 'quarantine',
      task_id: 'scan-1',
    })
    expect(post).toHaveBeenNthCalledWith(2, '/admin/api/dedup/clean/execute', { plan_id: 'plan-1' })
    expect(result).toMatchObject({ plan_id: 'plan-1', status: 'completed' })
  })

  it('files.clean 传递 action 并在单文件计划后执行冻结 plan', async () => {
    const post = vi
      .fn()
      .mockResolvedValueOnce({ success: true, data: { plan_id: 'plan-file-1' } })
      .mockResolvedValueOnce({
        success: true,
        data: { plan_id: 'plan-file-1', status: 'completed', success_count: 1, failed_count: 0 },
      })
    const dedupApi = withApiClient({ post }, () => useDedupApi())

    const result = await dedupApi.files.clean('file-1', { task_id: 'scan-1' })

    expect(post).toHaveBeenNthCalledWith(1, '/admin/api/dedup/files/file-1/clean', {
      action: 'trash',
      local_action: 'quarantine',
      task_id: 'scan-1',
    })
    expect(post).toHaveBeenNthCalledWith(2, '/admin/api/dedup/clean/execute', { plan_id: 'plan-file-1' })
    expect(result).toMatchObject({ plan_id: 'plan-file-1', status: 'completed' })
  })

  it('files.recommend 使用 POST 并透传当前扫描 task_id', async () => {
    const post = vi.fn().mockResolvedValue({
      success: true,
      data: {
        file_id: 'file 1',
        group_id: 'group-1',
        old_recommended_id: 'old',
        new_reclaimable_size: 123,
        message: 'ok',
      },
    })
    const dedupApi = withApiClient({ post }, () => useDedupApi())

    const result = await dedupApi.files.recommend('file 1', 'scan-1')

    expect(post).toHaveBeenCalledWith(
      '/admin/api/dedup/files/file%201/recommend?task_id=scan-1',
      undefined,
    )
    expect(result).toMatchObject({ file_id: 'file 1', group_id: 'group-1' })
  })

  it('files.clean 遇到阻塞计划时不执行 plan', async () => {
    const post = vi.fn().mockResolvedValueOnce({
      success: true,
      data: {
        plan_id: 'blocked-plan',
        summary: { executable_items: 0, blocked_items: 1 },
      },
    })
    const dedupApi = withApiClient({ post }, () => useDedupApi())

    await expect(dedupApi.files.clean('file-1')).rejects.toThrow('1 个文件无法清理，请刷新扫描结果')
    expect(post).toHaveBeenCalledTimes(1)
  })
})
