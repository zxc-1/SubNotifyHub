// config/api 单元测试
// 覆盖 Cloud115 QR fallback 在 ApiClient unwrap / success=false envelope 下的业务 payload 语义。

import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfigApi, type ConfigApi } from '@/features/config/api'

function jsonResponse(body: unknown, init: ResponseInit = {}): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
}

function withConfigApi(fetchImpl: typeof fetch): { api: ConfigApi; unmount: () => void } {
  vi.stubGlobal('fetch', fetchImpl)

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
  app.provide(API_KEY, new ApiClient())
  app.mount(host)

  return {
    api: api as ConfigApi,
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
})
