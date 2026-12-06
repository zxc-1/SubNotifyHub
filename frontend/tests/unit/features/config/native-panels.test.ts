// 面板里的原生卡片只在原生媒体后端可用时出现：后端没有原生接口（404）时面板和现在完全一样。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import type { Component } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import Cloud115Panel from '@/features/config/components/panels/Cloud115Panel.vue'
import EmbyPanel from '@/features/config/components/panels/EmbyPanel.vue'
import { makeCapabilities, makeHealth } from '../../../fixtures/media/jobs'
import { makeEmbyServer } from '../../../fixtures/media/integrations'
import { makeCloudAccount } from '../../../fixtures/media/subscriptions'
import { fail, ok, routeFetch, type Handler } from './native-fetch'

const fetchMock = vi.fn<typeof fetch>()

const NATIVE: Record<string, Handler> = {
  'GET /api/media/capabilities': () => ok(makeCapabilities()),
  'GET /api/media/health': () => ok(makeHealth()),
  'GET /api/media/emby/server': () => ok(makeEmbyServer()),
  'GET /api/media/cloud-accounts': () => ok([makeCloudAccount()]),
}
const NOT_DEPLOYED: Record<string, Handler> = {
  'GET /api/media/capabilities': () => fail('NOT_FOUND', 'Not Found', 404),
}

function mountPanel(panel: Component, routes: Record<string, Handler>) {
  const calls = routeFetch(fetchMock, routes)
  const w = mount(panel, {
    global: {
      plugins: [createPinia()],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { teleport: true },
    },
  })
  return { w, calls }
}

beforeEach(() => {
  localStorage.clear()
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => vi.unstubAllGlobals())

describe.each([
  ['Emby', EmbyPanel, 'emby/server'],
  ['115 网盘', Cloud115Panel, 'cloud-accounts'],
])('%s 面板', (_name, panel, path) => {
  it('原生后端不可用时没有原生卡片，也不读原生设置', async () => {
    const { w, calls } = mountPanel(panel, NOT_DEPLOYED)
    await flushPromises()
    expect(w.find('.native-card').exists()).toBe(false)
    expect(calls.some((c) => c.path.endsWith(path))).toBe(false)
  })

  it('原生后端可用时多一张原生卡片', async () => {
    const { w } = mountPanel(panel, NATIVE)
    await flushPromises()
    expect(w.find('.native-card').exists()).toBe(true)
    expect(w.get('.native-card .cfg-eyebrow').text()).toBe('原生媒体后端')
  })
})
