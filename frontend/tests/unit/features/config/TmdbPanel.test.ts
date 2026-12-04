// TMDB 面板：「测试 Key」按钮调用后端 /test/tmdb，提交的 Key 和结果状态与表单一致。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { nextTick } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfigStore } from '@/features/config/store'
import TmdbPanel from '@/features/config/components/panels/TmdbPanel.vue'

const fetchMock = vi.fn<typeof fetch>()
const cleanup: Array<() => void> = []

const SAVED = { settings_tmdb_api_key: 'ab****yz' }

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } })
}

async function mountPanel(values: Record<string, unknown> = {}) {
  const pinia = createPinia()
  const wrapper = mount(TmdbPanel, {
    global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } },
  })
  const store = useConfigStore(pinia)
  Object.assign(store.original, SAVED, values)
  Object.assign(store.current, SAVED, values)
  await nextTick()
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  return { wrapper: wrapper as VueWrapper, store }
}

function testButton(wrapper: VueWrapper) {
  const btn = wrapper.findAll('button').find((b) => b.text().includes('测试 Key'))
  if (!btn) throw new Error('test button not found')
  return btn
}

function testRequestBody(): Record<string, unknown> {
  const call = fetchMock.mock.calls.find(([url]) =>
    String(url).includes('/admin/api/config/test/tmdb'),
  )
  if (!call) throw new Error('test/tmdb was not requested')
  return JSON.parse(String(call[1]?.body ?? '{}'))
}

beforeEach(() => {
  localStorage.clear()
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  cleanup.splice(0).forEach((fn) => fn())
  vi.unstubAllGlobals()
})

describe('TmdbPanel test action', () => {
  it('sends an empty key for the masked saved value, so the backend tests the saved key', async () => {
    fetchMock.mockResolvedValue(
      json({ success: true, data: { message: 'TMDB 已接受这个 v3 API Key' } }),
    )
    const { wrapper, store } = await mountPanel()

    await testButton(wrapper).trigger('click')
    await flushPromises()

    expect(testRequestBody()).toEqual({ key: '' })
    expect(store.services.tmdb.status).toBe('ok')
  })

  it('submits a newly typed key so the test reflects the form', async () => {
    fetchMock.mockResolvedValue(json({ success: true, data: { message: 'ok' } }))
    const { wrapper, store } = await mountPanel()
    store.setField('settings_tmdb_api_key', 'fresh-v3-key')

    await testButton(wrapper).trigger('click')
    await flushPromises()

    expect(testRequestBody()).toEqual({ key: 'fresh-v3-key' })
  })

  it('keeps the backend reason when TMDB rejects the key', async () => {
    fetchMock.mockResolvedValue(
      json({
        success: false,
        error: {
          code: 'HTTP_ERROR',
          message: 'TMDB 拒绝了这个 Key：它以 eyJ 开头，是 v4 读取令牌',
        },
      }),
    )
    const { wrapper, store } = await mountPanel()

    await testButton(wrapper).trigger('click')
    await flushPromises()

    expect(store.services.tmdb.status).toBe('err')
    expect(store.services.tmdb.message).toContain('v4 读取令牌')
  })

  it('does not call the backend when no key is filled', async () => {
    const { wrapper, store } = await mountPanel({ settings_tmdb_api_key: '' })

    await testButton(wrapper).trigger('click')
    await flushPromises()

    expect(fetchMock).not.toHaveBeenCalled()
    expect(store.services.tmdb.status).toBe('idle')
    expect(wrapper.text()).toContain('未填写 API Key')
  })
})
