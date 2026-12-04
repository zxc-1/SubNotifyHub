// config/api 单元测试
// 覆盖 Cloud115 QR fallback 在 ApiClient unwrap / success=false envelope 下的业务 payload 语义。

import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h } from 'vue'
import { ApiClient } from '@/api/client'
import { AbortError } from '@/api/errors'
import { API_KEY } from '@/composables/useApi'
import { useConfigApi, type ConfigApi } from '@/features/config/api'

function jsonResponse(body: unknown, init: ResponseInit = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
}

function withConfigApi(fetchImpl: typeof fetch): {
  api: ConfigApi
  client: ApiClient
  unmount: () => void
} {
  vi.stubGlobal('fetch', fetchImpl)

  const client = new ApiClient()
  let api: ConfigApi | undefined
  const app = createApp(
    defineComponent({
      setup() {
        api = useConfigApi()
        return () => h('div')
      },
    }),
  )
  const host = document.createElement('div')
  document.body.appendChild(host)
  app.provide(API_KEY, client)
  app.mount(host)

  return {
    api: api as ConfigApi,
    client,
    unmount: () => {
      app.unmount()
      host.remove()
    },
  }
}

describe('useConfigApi Cloud115 QR', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('pollQrRaw 返回已 unwrap 的成功 payload', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(jsonResponse({ success: true, data: { status: 0, detail: 'waiting' } }))
    const { api, unmount } = withConfigApi(fetchMock)

    await expect(api.cloud115.pollQrRaw('qid-1', 'qt-1')).resolves.toEqual({
      status: 0,
      detail: 'waiting',
    })
    expect(fetchMock.mock.calls[0]?.[0]).toBe(
      '/admin/api/config/cloud115/qrcode/poll?qid=qid-1&qtoken=qt-1',
    )
    unmount()
  })

  it('pollQrRaw 从 success=false 的 error.details.payload 恢复扫码业务状态', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        success: false,
        error: {
          code: 'QR_COOKIE_MISSING',
          message: '扫码完成但未获取到 Cookie',
          details: { payload: { status: 2, detail: 'missing cookie' } },
        },
      }),
    )
    const { api, unmount } = withConfigApi(fetchMock)

    await expect(api.cloud115.pollQrRaw('qid-2', 'qt-2')).resolves.toEqual({
      status: 2,
      detail: 'missing cookie',
    })
    unmount()
  })

  it('pollQrRaw 在 payload 不带 detail 时用 error.message 补回失败原因', async () => {
    // 后端 {ok:false, status:2, detail:"…"} 经信封中间件后，detail 被挪到 error.message，
    // details.payload 只剩 {status:2}；不补回的话，弹窗只能显示 unknown。
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        success: false,
        error: {
          code: 'HTTP_ERROR',
          message: 'cookie 获取失败：timeout',
          details: { http_status: 200, payload: { status: 2 } },
        },
      }),
    )
    const { api, unmount } = withConfigApi(fetchMock)

    await expect(api.cloud115.pollQrRaw('qid-3', 'qt-3')).resolves.toEqual({
      status: 2,
      detail: 'cookie 获取失败：timeout',
    })
    unmount()
  })
})

describe('useConfigApi 迁移 export/import', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('export 以 POST /export 发送 include_secrets/passphrase 并返回 unwrap 后的 payload', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        success: true,
        data: { encrypted: false, payload: { meta: { kind: 'config-export' }, config: {} } },
      }),
    )
    const { api, unmount } = withConfigApi(fetchMock)

    await expect(
      api.migration.export({ include_secrets: true, passphrase: 'pw-123' }),
    ).resolves.toEqual({
      encrypted: false,
      payload: { meta: { kind: 'config-export' }, config: {} },
    })

    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe('/admin/api/config/export')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({
      include_secrets: true,
      passphrase: 'pw-123',
    })
    unmount()
  })

  it('export 兼容旧 ok-shape 信封并剥掉 ok', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        ok: true,
        encrypted: true,
        payload: { alg: 'AES-256-GCM', ciphertext: 'xxx' },
      }),
    )
    const { api, unmount } = withConfigApi(fetchMock)

    await expect(api.migration.export({ include_secrets: false })).resolves.toEqual({
      encrypted: true,
      payload: { alg: 'AES-256-GCM', ciphertext: 'xxx' },
    })
    unmount()
  })

  it('import 以 POST /import 发送 file/passphrase 并返回保存结果', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(
        jsonResponse({ success: true, data: { flash: { type: 'success', message: 'ok' } } }),
      )
    const { api, unmount } = withConfigApi(fetchMock)

    const file = { meta: { kind: 'config-export' }, config: { emby: {} } }
    await expect(api.migration.import({ file, passphrase: 'pw' })).resolves.toEqual({
      flash: { type: 'success', message: 'ok' },
    })

    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe('/admin/api/config/import')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({ file, passphrase: 'pw' })
    unmount()
  })

  it('import 保留后端返回的 ignored_fields', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({
        success: true,
        data: {
          flash: { title: '已保存', body: 'ok' },
          ignored_fields: ['cloud115.removed_field'],
        },
      }),
    )
    const { api, unmount } = withConfigApi(fetchMock)
    const file = { meta: { kind: 'config-export', schema_version: 1 }, config: {} }

    await expect(api.migration.import({ file })).resolves.toMatchObject({
      ignored_fields: ['cloud115.removed_field'],
    })
    unmount()
  })
})

describe('useConfigApi 按接口设超时', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  // ApiClient 默认 15 秒就放弃；这几个接口在后端要等更久，被前端提前判成失败。
  it.each([
    ['emby', (api: ConfigApi) => api.tests.emby({ url: 'http://e', key: 'k' }), 30_000],
    ['cloud115', (api: ConfigApi) => api.tests.cloud115(), 35_000],
    ['mediahelp', (api: ConfigApi) => api.tests.mediahelp(), 35_000],
  ])('%s 测试用更长的超时', async (_name, call, timeoutMs) => {
    const post = vi.spyOn(ApiClient.prototype, 'post')
    const get = vi.spyOn(ApiClient.prototype, 'get')
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(jsonResponse({ success: true, data: {} }))
    const { api, unmount } = withConfigApi(fetchMock)

    await call(api)

    const calls = [...post.mock.calls.map((c) => c[2]), ...get.mock.calls.map((c) => c[2])]
    expect(calls).toContainEqual(expect.objectContaining({ timeoutMs }))
    unmount()
  })

  it('HDHive 单账号签到放宽超时；全部签到只是发起后台任务，用默认超时', async () => {
    const post = vi.spyOn(ApiClient.prototype, 'post')
    const job = {
      id: 'job-1',
      status: 'running',
      started_at: '2026-10-30T09:00:00',
      finished_at: '',
      total: 3,
      done: 0,
      results: [],
      detail: '',
    }
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse({ success: true, data: { results: [] } }))
      .mockResolvedValueOnce(jsonResponse({ success: true, data: { job } }, { status: 202 }))
    const { api, unmount } = withConfigApi(fetchMock)

    await api.hdhive.runCheckin({ username: 'alice' })
    await expect(api.hdhive.startCheckinAll()).resolves.toEqual(job)

    expect(post.mock.calls[0]?.[2]).toEqual(expect.objectContaining({ timeoutMs: 120_000 }))
    expect(post.mock.calls[1]?.[0]).toBe('/admin/api/hdhive/checkin/run')
    expect(post.mock.calls[1]?.[1]).toEqual({ scope: 'all' })
    expect(post.mock.calls[1]?.[2]?.timeoutMs).toBeUndefined()
    unmount()
  })

  it('HDHive 查后台签到任务：还没有任务时返回 null', async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValue(jsonResponse({ success: true, data: { job: null } }))
    const { api, unmount } = withConfigApi(fetchMock)

    await expect(api.hdhive.checkinJob()).resolves.toBeNull()
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/admin/api/hdhive/checkin/job')
    expect(fetchMock.mock.calls[0]?.[1]?.method).toBe('GET')
    unmount()
  })
})

// 请求挂着，直到被取消或测试手动给出响应
function stalledFetch() {
  const pending: Array<(r: Response) => void> = []
  const fetchMock = vi.fn<typeof fetch>(
    (_input, init) =>
      new Promise<Response>((resolve, reject) => {
        pending.push(resolve)
        init?.signal?.addEventListener('abort', () =>
          reject(new DOMException('aborted', 'AbortError')),
        )
      }),
  )
  return { fetchMock, pending }
}

describe('useConfigApi 离开配置页时', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  // 保存、导入、补发、标记处理、签到在后端开始执行后就撤不回了。前端放弃等待只会丢掉结果，
  // 还会把可能已经成功的操作报成失败（补发失败还会引人再点一次）。所以等到结果再说。
  it.each([
    ['保存配置', (api: ConfigApi) => api.config.save({ settings: { emby_base_url: 'http://e' } })],
    ['导入配置', (api: ConfigApi) => api.migration.import({ file: { settings: {} } })],
    ['补发死信', (api: ConfigApi) => api.deadletters.replay('dl-1')],
    ['标记死信已处理', (api: ConfigApi) => api.deadletters.dismiss('dl-1')],
    ['单账号签到', (api: ConfigApi) => api.hdhive.runCheckin({ username: 'alice' })],
    ['全部签到', (api: ConfigApi) => api.hdhive.startCheckinAll()],
  ])('%s：不取消，等到后端的结果', async (_name, call) => {
    const { fetchMock, pending } = stalledFetch()
    const { api, client, unmount } = withConfigApi(fetchMock)

    const done = Promise.resolve(call(api)).then(() => 'settled')
    client.abortInflight('route-change')
    expect(fetchMock).toHaveBeenCalledTimes(1)
    pending[0]?.(jsonResponse({ success: true, data: {} }))

    await expect(done).resolves.toBe('settled')
    unmount()
  })

  // 读取和测试没有副作用：照旧取消，离开后不再写页面状态
  it.each([
    ['读取配置', (api: ConfigApi) => api.config.load()],
    ['测试 Emby', (api: ConfigApi) => api.tests.emby({ url: 'http://e', key: 'k' })],
    ['读取死信列表', (api: ConfigApi) => api.deadletters.list()],
  ])('%s：照旧取消', async (_name, call) => {
    const { fetchMock } = stalledFetch()
    const { api, client, unmount } = withConfigApi(fetchMock)

    const done = call(api)
    client.abortInflight('route-change')

    await expect(done).rejects.toBeInstanceOf(AbortError)
    unmount()
  })
})
