import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h } from 'vue'
import { ApiClient } from '@/api/client'
import { ApiError } from '@/api/errors'
import { API_KEY } from '@/composables/useApi'
import { useRapidApi, type RapidApi } from '@/features/rapid/api'
import { translateError } from '@/features/rapid/types'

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
        data: { mode: 'discovered', checked_at: '2026-07-12T00:00:00Z', providers: [] },
      }),
    )
    const { api, unmount } = withRapidApi(fetchMock)

    await expect(api.capabilities.get()).resolves.toEqual({
      mode: 'discovered',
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
          mode: 'legacy_create_probe',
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
