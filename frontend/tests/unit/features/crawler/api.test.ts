import { describe, expect, it, vi } from 'vitest'
import { createApp } from 'vue'
import type { ApiClient } from '@/api/client'
import { AbortError } from '@/api/errors'
import { API_KEY } from '@/composables/useApi'
import { CD2_TEST_TIMEOUT_MS, IMPORT_TIMEOUT_MS, useCrawlerApi } from '@/features/crawler/api'

function withApiClient<T>(api: Partial<ApiClient>, fn: () => T): T {
  const app = createApp({})
  app.provide(API_KEY, api as ApiClient)
  return app.runWithContext(fn)
}

describe('useCrawlerApi', () => {
  it('posters.deliver sends an explicit auto-mode contract for wall quick delivery', async () => {
    const post = vi.fn().mockResolvedValue({
      success: true,
      data: { queued: true, mode: 'auto', requested_article_id: '123' },
    })
    const crawlerApi = withApiClient({ post }, () => useCrawlerApi())

    await crawlerApi.posters.deliver('123', { mode: 'auto' })

    expect(post).toHaveBeenCalledWith('/admin/crawler/api/posters/deliver?id=123', {
      mode: 'auto',
    })
  })

  it('posters.deliver carries the selected candidate in explicit mode', async () => {
    const post = vi.fn().mockResolvedValue({
      success: true,
      data: { queued: true, mode: 'explicit', selected_article_id: '456' },
    })
    const crawlerApi = withApiClient({ post }, () => useCrawlerApi())

    await crawlerApi.posters.deliver('123', {
      mode: 'explicit',
      selected_article_id: '456',
    })

    expect(post).toHaveBeenCalledWith('/admin/crawler/api/posters/deliver?id=123', {
      mode: 'explicit',
      selected_article_id: '456',
    })
  })

  it('posters.list uses short frontend cache to avoid refetching wall data on every entry', async () => {
    const get = vi.fn().mockResolvedValue({ success: true, data: [] })
    const crawlerApi = withApiClient({ get, post: vi.fn() }, () => useCrawlerApi())

    await crawlerApi.posters.list()

    expect(get).toHaveBeenCalledWith('/admin/crawler/api/posters', undefined, {
      cacheMs: 5 * 60 * 1000,
    })
  })

  it('stats.sectionStock 默认 source 锁定为 canonical sehuatang', async () => {
    const get = vi.fn().mockResolvedValue({ success: true, data: [] })
    const crawlerApi = withApiClient({ get, post: vi.fn() }, () => useCrawlerApi())

    await crawlerApi.stats.sectionStock()

    const [path] = get.mock.calls[0]
    expect(path).toBe('/admin/crawler/api/stats/section-stock?source=sehuatang')
  })

  it('posters.refreshExternalMeta sends force=false for automatic refresh', async () => {
    const post = vi.fn().mockResolvedValue({
      success: true,
      data: { externalMeta: { status: 'fresh', provider: 'javdb' } },
    })
    const crawlerApi = withApiClient({ post }, () => useCrawlerApi())

    await crawlerApi.posters.refreshExternalMeta('123', { force: false })

    expect(post).toHaveBeenCalledWith(
      '/admin/crawler/api/posters/123/external-meta/refresh?force=false',
      undefined,
    )
  })

  it('posters.refreshExternalMeta sends provider query for manual provider selection', async () => {
    const post = vi.fn().mockResolvedValue({
      success: true,
      data: { externalMeta: { status: 'fresh', provider: 'javbus' } },
    })
    const crawlerApi = withApiClient({ post }, () => useCrawlerApi())

    await crawlerApi.posters.refreshExternalMeta('123', { force: true, provider: ' javbus ' })

    expect(post).toHaveBeenCalledWith(
      '/admin/crawler/api/posters/123/external-meta/refresh?force=true&provider=javbus',
      undefined,
    )
  })

  it('sources.cloud115Downpaths reads the 115 offline root folders', async () => {
    const get = vi.fn().mockResolvedValue({
      success: true,
      data: { folders: [{ cid: 101, name: 'Offline', selected: false }] },
    })
    const crawlerApi = withApiClient({ get }, () => useCrawlerApi())

    const result = await crawlerApi.sources.cloud115Downpaths()

    expect(get).toHaveBeenCalledWith('/admin/api/dedup/sources/115/downpaths', undefined, {
      cacheMs: 120000,
    })
    expect(result.folders).toEqual([{ cid: 101, name: 'Offline', selected: false }])
  })

  it('sources.cloud115Folders queries child folders by cid for lazy tree expansion', async () => {
    const get = vi.fn().mockResolvedValue({
      success: true,
      data: { cid: 101, offset: 0, limit: 200, total: 1, folders: [{ cid: 202, name: 'Movies' }] },
    })
    const crawlerApi = withApiClient({ get }, () => useCrawlerApi())

    const result = await crawlerApi.sources.cloud115Folders(101)

    expect(get).toHaveBeenCalledWith(
      '/admin/api/dedup/sources/115/folders?cid=101&offset=0&limit=200',
      undefined,
      { cacheMs: 120000 },
    )
    expect(result.folders).toEqual([{ cid: 202, name: 'Movies' }])
  })
})

describe('useCrawlerApi.imports', () => {
  function makeFile(): File {
    return new File(['x'], 'nsfw.db', { type: 'application/octet-stream' })
  }

  it('preview 走受控 XHR 上传 helper，返回 queued preview job（不再同步返回 ImportPreview）', async () => {
    // preview 现在走后台 job：上传完立即返回 queued preview job，统计在后续轮询的 job.preview。
    const uploadFormWithProgress = vi
      .fn()
      .mockResolvedValue({ job_id: 'job_1', import_id: 'imp_1', status: 'queued', kind: 'preview' })
    const onProgress = vi.fn()
    const controller = new AbortController()
    const crawlerApi = withApiClient({ uploadFormWithProgress }, () => useCrawlerApi())

    const res = await crawlerApi.imports.preview(makeFile(), {
      onProgress,
      signal: controller.signal,
    })

    expect(res.job_id).toBe('job_1')
    expect(res.status).toBe('queued')
    const [path, form, opts] = uploadFormWithProgress.mock.calls[0]
    expect(path).toBe('/admin/crawler/api/import/preview')
    expect(form).toBeInstanceOf(FormData)
    expect((form as FormData).get('file')).toBeInstanceOf(File)
    expect(opts.timeoutMs).toBe(IMPORT_TIMEOUT_MS)
    expect(opts.onProgress).toBe(onProgress)
    expect(opts.signal).toBe(controller.signal)
  })

  it('preview abort 时向上抛 AbortError（视为用户取消，不吞掉）', async () => {
    const uploadFormWithProgress = vi.fn().mockRejectedValue(new AbortError('上传已取消'))
    const crawlerApi = withApiClient({ uploadFormWithProgress }, () => useCrawlerApi())

    await expect(crawlerApi.imports.preview(makeFile())).rejects.toBeInstanceOf(AbortError)
  })

  it('apply 走 api.post JSON body，返回完整 queued ImportJob', async () => {
    const post = vi
      .fn()
      .mockResolvedValue({ success: true, data: { job_id: 'job_1', status: 'queued' } })
    const crawlerApi = withApiClient({ post }, () => useCrawlerApi())

    const job = await crawlerApi.imports.apply({ import_id: 'imp_1', confirm: true })

    expect(job.job_id).toBe('job_1')
    expect(job.status).toBe('queued')
    const [path, body] = post.mock.calls[0]
    expect(path).toBe('/admin/crawler/api/import/apply')
    expect(body).toEqual({ import_id: 'imp_1', confirm: true })
  })

  it('jobStatus 走 api.get，返回 ImportJob', async () => {
    const get = vi.fn().mockResolvedValue({
      success: true,
      data: { job_id: 'job_1', status: 'running', phase: 'reading' },
    })
    const crawlerApi = withApiClient({ get }, () => useCrawlerApi())

    const job = await crawlerApi.imports.jobStatus('job_1')

    expect(job.status).toBe('running')
    expect(job.phase).toBe('reading')
    const [path] = get.mock.calls[0]
    expect(path).toBe('/admin/crawler/api/import/jobs/job_1')
  })

  it('jobStatus succeeded 时保留最终 ImportApplyResult result', async () => {
    const get = vi.fn().mockResolvedValue({
      success: true,
      data: {
        job_id: 'job_1',
        import_id: 'imp_1',
        status: 'succeeded',
        phase: 'done',
        progress_rows: 10,
        total_rows: 10,
        result: {
          applied: true,
          import_id: 'imp_1',
          insert_rows: 3,
          update_rows: 1,
          skip_rows: 6,
          backup_id: 'bak_1',
          backup_name: '20260706-153500-public.db',
        },
        error: null,
      },
    })
    const crawlerApi = withApiClient({ get }, () => useCrawlerApi())

    const job = await crawlerApi.imports.jobStatus('job_1')

    expect(job.status).toBe('succeeded')
    expect(job.result?.applied).toBe(true)
    expect(job.result?.backup_name).toBe('20260706-153500-public.db')
  })

  it('posters.clearCache 清理 posters GET 缓存，避免导入后回退旧列表', () => {
    const clearCache = vi.fn()
    const crawlerApi = withApiClient({ clearCache }, () => useCrawlerApi())

    crawlerApi.posters.clearCache()

    expect(clearCache).toHaveBeenCalledWith('/admin/crawler/api/posters')
  })
})

describe('useCrawlerApi CD2 测试连接', () => {
  it('testCd2 的超时够 CloudAPI 登录加读目录（各 10 秒）', async () => {
    const post = vi.fn().mockResolvedValue({ success: true, data: { message: 'ok' } })
    const crawlerApi = withApiClient({ post }, () => useCrawlerApi())

    await crawlerApi.settings.testCd2({ cd2_mode: 'cloudapi' })

    expect(post).toHaveBeenCalledWith(
      '/admin/crawler/api/settings/test-cd2',
      { cd2_mode: 'cloudapi' },
      { timeoutMs: CD2_TEST_TIMEOUT_MS },
    )
    expect(CD2_TEST_TIMEOUT_MS).toBeGreaterThanOrEqual(25_000)
  })
})

describe('useCrawlerApi tasks.run', () => {
  // 后端 /tasks/run 同步跑完整个 run-once 才返回（默认预算 120 秒，单板块 1 页实测 30 秒）；
  // 用全局 15 秒超时会在抓取还在进行时就报「运行失败：请求超时」
  it('uses a timeout longer than the backend run-once budget', async () => {
    const post = vi.fn().mockResolvedValue({ success: true, data: { got: 3 } })
    const crawlerApi = withApiClient({ post }, () => useCrawlerApi())

    await crawlerApi.tasks.run('plan-1')

    const [path, body, opts] = post.mock.calls[0]
    expect(path).toBe('/admin/crawler/api/tasks/run?id=plan-1')
    expect(body).toBeNull()
    expect(opts?.timeoutMs).toBeGreaterThanOrEqual(130_000)
  })
})
