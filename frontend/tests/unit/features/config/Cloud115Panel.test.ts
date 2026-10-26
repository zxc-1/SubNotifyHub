// 115 面板：后端 {ok:false} 经信封层变成抛错，面板要在 catch 里分辨「MediaHelp 未配置」；
// Cookie 检查的结果要落到概览卡上。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { nextTick } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfirm } from '@/composables/useConfirm'
import { useConfigStore } from '@/features/config/store'
import Cloud115Panel from '@/features/config/components/panels/Cloud115Panel.vue'

const fetchMock = vi.fn<typeof fetch>()
const cleanup: Array<() => void> = []

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } })
}

function route(handlers: Record<string, unknown>) {
  fetchMock.mockImplementation(async (input) => {
    const url = String(input)
    for (const [part, body] of Object.entries(handlers)) {
      if (url.includes(part)) return json(body)
    }
    return json({ success: true, data: {} })
  })
}

async function mountPanel() {
  const pinia = createPinia()
  const wrapper = mount(Cloud115Panel, {
    global: {
      plugins: [pinia],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { teleport: true },
    },
  })
  const store = useConfigStore(pinia)
  Object.assign(store.original, { cloud115_cookie: 'UID=1****cd', cloud115_qr_app: 'web' })
  Object.assign(store.current, { cloud115_cookie: 'UID=1****cd', cloud115_qr_app: 'web' })
  await nextTick()
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  return { wrapper: wrapper as VueWrapper, store }
}

beforeEach(() => {
  localStorage.clear()
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  cleanup.splice(0).forEach((fn) => fn())
  useConfirm().answer(false)
  vi.unstubAllGlobals()
})

describe('Cloud115Panel', () => {
  it('offers to open the MediaHelp panel when the backend says MediaHelp is not configured', async () => {
    route({
      '/cloud115/sync-from-mediahelp': {
        success: false,
        error: {
          code: 'HTTP_ERROR',
          message: 'MEDIAHELP_BASE 未配置',
          details: { http_status: 200 },
        },
      },
    })
    const { wrapper } = await mountPanel()

    await wrapper.get('[data-action="sync-from-mediahelp"]').trigger('click')
    await flushPromises()

    const { state } = useConfirm()
    expect(state.open).toBe(true)
    expect(state.title).toBe('尚未配置 MediaHelp')
  })

  it('shows the cookie check result (UID, default offline path) in the account banner', async () => {
    route({
      '/test/cloud115': {
        success: true,
        data: { uid: '12345', downpath_count: 3, selected: { name: '云下载', file_id: 1 } },
      },
    })
    const { wrapper, store } = await mountPanel()

    const btn = wrapper.findAll('button').find((b) => b.text().includes('检查 Cookie'))!
    await btn.trigger('click')
    await flushPromises()

    expect(store.services.cloud115.status).toBe('ok')
    const card = wrapper.get('.c115-account')
    expect(card.text()).toContain('12345')
    expect(card.text()).toContain('云下载')
  })
})
