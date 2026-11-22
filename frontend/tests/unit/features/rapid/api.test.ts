import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h } from 'vue'
import { ApiClient } from '@/api/client'
import { ApiError } from '@/api/errors'
import { API_KEY } from '@/composables/useApi'
import { useRapidApi, type RapidApi } from '@/features/rapid/api'
import { ERROR_MESSAGES, translateError } from '@/features/rapid/types'

function jsonResponse(body: unknown, init: ResponseInit = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
}

function withRapidApi(fetchImpl: typeof fetch): { api: RapidApi; unmount: () => void } {
  vi.stubGlobal('fetch', fetchImpl)
  let api: RapidApi | undefined
  const app = createApp(
    defineComponent({
      setup() {
        api = useRapidApi()
        return () => h('div')
      },
    }),
  )
  const host = document.createElement('div')
  document.body.appendChild(host)
  app.provide(API_KEY, new ApiClient())
  app.mount(host)
  return {
    api: api as RapidApi,
    unmount: () => {
      app.unmount()
      host.remove()
    },
  }
}

describe('Rapid capability API', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('capabilities.get 解包 envelope 并默认不发送 refresh query', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        success: true,
        data: { mode: 'native', checked_at: '2026-07-12T00:00:00Z', providers: [] },
      }),
    )
    const { api, unmount } = withRapidApi(fetchMock)

    await expect(api.capabilities.get()).resolves.toEqual({
      mode: 'native',
      checked_at: '2026-07-12T00:00:00Z',
      providers: [],
    })
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/netdisk-rapid/capabilities')
    unmount()
  })

  it('capabilities.get(true) 发送 refresh=true 并透传 AbortSignal', async () => {
    const controller = new AbortController()
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        success: true,
        data: {
          mode: 'native',
          checked_at: '2026-07-12T00:00:00Z',
          providers: [],
        },
      }),
    )
    const { api, unmount } = withRapidApi(fetchMock)

    await api.capabilities.get(true, controller.signal)

    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe('/api/netdisk-rapid/capabilities?refresh=true')
    const forwardedSignal = init?.signal as AbortSignal
    expect(forwardedSignal.aborted).toBe(false)
    controller.abort()
    expect(forwardedSignal.aborted).toBe(true)
    unmount()
  })

  it('capability error envelope 映射为 ApiError', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        success: false,
        error: { code: 'OPENLIST_CAPABILITY_CHECK_FAILED', message: '能力检测失败' },
      }),
    )
    const { api, unmount } = withRapidApi(fetchMock)

    await expect(api.capabilities.get()).rejects.toMatchObject({
      code: 'OPENLIST_CAPABILITY_CHECK_FAILED',
    } satisfies Partial<ApiError>)
    unmount()
  })

  it('历史未知错误码回退到任务保存的脱敏 message', () => {
    const legacyCode = ['OPENLIST', 'FALLBACK', 'UNAVAILABLE'].join('_')
    expect(translateError(legacyCode, '请在 OpenList 配置对应驱动')).toBe(
      '请在 OpenList 配置对应驱动',
    )
  })

  it('退休执行错误给出新的分享入口，历史错误不引导配置退休服务', () => {
    expect(translateError('OPENLIST_RETIRED')).toContain('重新提交分享链接')
    expect(translateError('TARGET_TYPE_RETIRED')).toContain('115 Cookie')
    expect(translateError('TARGET_UPLOAD_OUTCOME_UNKNOWN')).toContain('核验')
    expect(ERROR_MESSAGES.OPENLIST_PROVIDER_NOT_CONFIGURED).not.toContain('请在 PowerList')
  })

  it('tasks.confirm 请求确认端点并解包 receipt', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        success: true,
        data: {
          task_id: 'task 1',
          kind: 'task',
          status: 'pending',
          accepted_at: '2026-07-25T00:00:00Z',
        },
      }),
    )
    const { api, unmount } = withRapidApi(fetchMock)

    await expect(api.tasks.confirm('task 1')).resolves.toMatchObject({
      task_id: 'task 1',
      status: 'pending',
    })
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/netdisk-rapid/tasks/task%201/confirm')
    expect(fetchMock.mock.calls[0]?.[1]).toMatchObject({ method: 'POST' })
    unmount()
  })

  it('tasks.delete 请求 DELETE 端点并解包结果', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(
        jsonResponse({ success: true, data: { task_id: 'task 1', deleted: true } }),
      )
    const { api, unmount } = withRapidApi(fetchMock)

    await expect(api.tasks.delete('task 1')).resolves.toEqual({
      task_id: 'task 1',
      deleted: true,
    })
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/netdisk-rapid/tasks/task%201')
    expect(fetchMock.mock.calls[0]?.[1]).toMatchObject({ method: 'DELETE' })
    unmount()
  })
})

describe('Native share API', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('sources list 解包公开字段，PUT 只发送填写的值', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        jsonResponse({
          success: true,
          data: {
            items: [
              {
                provider: 'quark_share',
                provider_id: 'quark',
                label: '夸克',
                configured: false,
                fields: ['cookie'],
              },
            ],
          },
        }),
      )
      .mockResolvedValueOnce(
        jsonResponse({
          success: true,
          data: { provider_id: 'quark', configured: true, revision: 2 },
        }),
      )
    const { api, unmount } = withRapidApi(fetchMock)
    expect(api.capabilities).not.toHaveProperty('probe')
    expect(await api.sources.list()).toMatchObject([{ provider_id: 'quark', fields: ['cookie'] }])
    expect(await api.sources.configure('quark', { cookie: 'entered-cookie' })).toEqual({
      provider_id: 'quark',
      configured: true,
      revision: 2,
    })
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/netdisk-rapid/sources')
    expect(fetchMock.mock.calls[1]?.[0]).toBe('/api/netdisk-rapid/sources/quark')
    expect(fetchMock.mock.calls[1]?.[1]).toMatchObject({
      method: 'PUT',
      body: JSON.stringify({ values: { cookie: 'entered-cookie' } }),
    })
    unmount()
  })

  it('分享列表 POST 携带目录 ref，selection 返回文件 receipts 或 batch receipt', async () => {
    const receipts = [{ task_id: 't-1', kind: 'task', status: 'pending', accepted_at: '' }]
    const batch = { batch_id: 'b-1', kind: 'batch', status: 'pending' }
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse({ success: true, data: { entries: [], total: 0 } }))
      .mockResolvedValueOnce(jsonResponse({ success: true, data: receipts }))
      .mockResolvedValueOnce(jsonResponse({ success: true, data: batch }))
    const { api, unmount } = withRapidApi(fetchMock)
    await expect(
      api.shares.list({ raw_url: 'https://share.test/id', password: 'code', cid: 'dir-ref' }),
    ).resolves.toEqual({ entries: [], total: 0 })
    const selection = {
      raw_url: 'https://share.test/id',
      refs: ['file-ref'],
      target_cid: '0',
      target_type: '115_normal' as const,
    }
    await expect(api.shares.selection(selection)).resolves.toEqual(receipts)
    await expect(
      api.shares.selection({ ...selection, refs: ['dir-ref'], directory: true }),
    ).resolves.toEqual(batch)
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/netdisk-rapid/shares/list')
    expect(fetchMock.mock.calls[0]?.[1]).toMatchObject({
      method: 'POST',
      body: JSON.stringify({ raw_url: 'https://share.test/id', password: 'code', cid: 'dir-ref' }),
    })
    expect(fetchMock.mock.calls[1]?.[0]).toBe('/api/netdisk-rapid/shares/selection')
    expect(fetchMock.mock.calls[1]?.[1]).toMatchObject({
      method: 'POST',
      body: JSON.stringify(selection),
    })
    expect(fetchMock.mock.calls[2]?.[1]).toMatchObject({
      method: 'POST',
      body: JSON.stringify({ ...selection, refs: ['dir-ref'], directory: true }),
    })
    unmount()
  })
})

describe('Source login API', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('login.start/poll/cancel 走 login-sessions 资源并解包 envelope', async () => {
    const session = {
      session_id: 'sid/1',
      provider_id: 'aliyun',
      method: 'qr',
      status: 'pending',
      message: null,
      expires_at: '2026-01-01T00:02:00+00:00',
      configured: false,
    }
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        jsonResponse({ success: true, data: { ...session, qr_image: 'data:x' } }),
      )
      .mockResolvedValueOnce(
        jsonResponse({ success: true, data: { ...session, status: 'scanned' } }),
      )
      .mockResolvedValueOnce(
        jsonResponse({ success: true, data: { session_id: 'sid/1', cancelled: true } }),
      )
    const { api, unmount } = withRapidApi(fetchMock)

    await expect(api.login.start('aliyun', 'qr')).resolves.toMatchObject({ qr_image: 'data:x' })
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/netdisk-rapid/login-sessions')
    expect(fetchMock.mock.calls[0]?.[1]).toMatchObject({
      method: 'POST',
      body: JSON.stringify({ provider_id: 'aliyun', method: 'qr' }),
    })

    await expect(api.login.poll('sid/1')).resolves.toMatchObject({ status: 'scanned' })
    expect(fetchMock.mock.calls[1]?.[0]).toBe('/api/netdisk-rapid/login-sessions/sid%2F1')

    await api.login.cancel('sid/1')
    expect(fetchMock.mock.calls[2]?.[0]).toBe('/api/netdisk-rapid/login-sessions/sid%2F1')
    expect(fetchMock.mock.calls[2]?.[1]).toMatchObject({ method: 'DELETE' })
    unmount()
  })

  it('login.poll 容忍约 30 秒的上游长轮询（百度），45 秒才判超时', async () => {
    vi.useFakeTimers()
    try {
      const fetchMock = vi.fn<typeof fetch>(
        (_input, init) =>
          new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener('abort', () =>
              reject(new DOMException('aborted', 'AbortError')),
            )
          }),
      )
      const { api, unmount } = withRapidApi(fetchMock)
      const outcome = api.login.poll('sid').then(
        () => 'resolved',
        (error: Error) => error.name,
      )
      await vi.advanceTimersByTimeAsync(40_000)
      const early = await Promise.race([outcome, Promise.resolve('still-waiting')])
      expect(early).toBe('still-waiting')
      await vi.advanceTimersByTimeAsync(6_000)
      await expect(outcome).resolves.toBe('TimeoutError')
      unmount()
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('115 save-location API', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('targets.cloud115Folders 列出某个 115 目录下的子文件夹（与去重同一个 CLOUD115_COOKIE）', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        success: true,
        data: { cid: 42, offset: 200, limit: 200, total: 201, folders: [{ cid: 7, name: '电影' }] },
      }),
    )
    const { api, unmount } = withRapidApi(fetchMock)

    await expect(api.targets.cloud115Folders('42', { offset: 200 })).resolves.toEqual({
      folders: [{ cid: '7', name: '电影' }],
      total: 201,
      next_offset: null,
    })
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/admin/api/dedup/sources/115/folders?cid=42&offset=200&limit=200')
    unmount()
  })

  it('还有下一页时给出 next_offset；未配置 Cookie 的业务错误映射为 ApiError', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        jsonResponse({ success: true, data: { cid: 0, offset: 0, limit: 200, total: 450, folders: [{ cid: 1, name: 'A' }] } }),
      )
      .mockResolvedValueOnce(
        jsonResponse({ success: false, error: { code: 'dedup.sources.cloud115_not_configured', message: '未配置 CLOUD115_COOKIE' } }),
      )
    const { api, unmount } = withRapidApi(fetchMock)

    await expect(api.targets.cloud115Folders('0')).resolves.toMatchObject({ next_offset: 200 })
    const err = await api.targets.cloud115Folders('0').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).code).toBe('dedup.sources.cloud115_not_configured')
    unmount()
  })
})
