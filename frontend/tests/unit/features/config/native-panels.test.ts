// 面板里的原生卡片只在原生媒体后端可用时出现：后端没有原生接口（404）时面板和现在完全一样。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import type { Component } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import Cloud115Panel from '@/features/config/components/panels/Cloud115Panel.vue'
import EmbyPanel from '@/features/config/components/panels/EmbyPanel.vue'
import HdhivePanel from '@/features/config/components/panels/HdhivePanel.vue'
import NotifierPanel from '@/features/config/components/panels/NotifierPanel.vue'
import RapidPanel from '@/features/config/components/panels/RapidPanel.vue'
import { makeCapabilities, makeHealth } from '../../../fixtures/media/jobs'
import {
  makeEmbyServer,
  makeNotificationStatus,
  makeRe0Account,
} from '../../../fixtures/media/integrations'
import { makeConfigView } from '../../../fixtures/media/settings'
import { makeCloudAccount } from '../../../fixtures/media/subscriptions'
import { fail, ok, routeFetch, type Handler } from './native-fetch'

// HDHive 面板读 ?advanced=1；这里不挂路由
vi.mock('vue-router', async (importOriginal) => ({
  ...(await importOriginal<typeof import('vue-router')>()),
  useRoute: () => ({ query: {} }),
}))

const fetchMock = vi.fn<typeof fetch>()

const NATIVE: Record<string, Handler> = {
  'GET /api/media/capabilities': () => ok(makeCapabilities()),
  'GET /api/media/health': () => ok(makeHealth()),
  'GET /api/media/emby/server': () => ok(makeEmbyServer()),
  'GET /api/media/config-tools/notifications/status': () => ok(makeNotificationStatus()),
  'GET /api/media/config': () => ok(makeConfigView()),
  'GET /api/media/search/sources': () => ok({ items: [], next_cursor: null, total: 0 }),
  'GET /api/media/search/re0/account': () => ok(makeRe0Account()),
  'GET /api/media/cloud-accounts': () =>
    ok([
      makeCloudAccount(),
      makeCloudAccount({ binding_id: 'bquark', provider_id: 'quark', name: '夸克主号' }),
    ]),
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
  ['秒传', RapidPanel, 'cloud-accounts'],
  ['通知器', NotifierPanel, 'notifications/status'],
  ['HDHive', HdhivePanel, '/api/media/config'],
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

describe('网盘账号卡片放在哪', () => {
  it('115 面板只列 115 账号，秒传面板只列夸克、UC、天翼', async () => {
    const c115 = mountPanel(Cloud115Panel, NATIVE)
    await flushPromises()
    expect(c115.w.findAll('[data-account]').map((r) => r.attributes('data-account'))).toEqual([
      'binding_115',
    ])
    const rapid = mountPanel(RapidPanel, NATIVE)
    await flushPromises()
    expect(rapid.w.findAll('[data-account]').map((r) => r.attributes('data-account'))).toEqual([
      'bquark',
    ])
    expect(rapid.w.get('.native-card h3').text()).toBe('原生媒体用的夸克、UC、天翼账号')
  })
})

describe('HDHive 面板的订阅搜索', () => {
  it('搜索方式和官方接口授权两张卡片，写明和签到账号是两回事，共用一次配置读取', async () => {
    const { w, calls } = mountPanel(HdhivePanel, NATIVE)
    await flushPromises()
    const section = w.get('[data-role="re0-native"]')
    // 不叫「资源搜索」：那是集成总线里管全局搜索来源的面板
    expect(section.get('.svc-section-title').text()).toBe('订阅搜索')
    expect(section.findAll('.native-card h3').map((h) => h.text())).toEqual([
      '原生订阅搜 HDHive',
      'HDHive 官方接口授权',
    ])
    expect(section.text()).toContain('和上面的签到账号是两回事')
    expect(calls.filter((c) => c.path === '/api/media/config')).toHaveLength(1)
  })

  it('原生后端不可用时不读授权状态', async () => {
    const { calls } = mountPanel(HdhivePanel, NOT_DEPLOYED)
    await flushPromises()
    expect(calls.some((c) => c.path.startsWith('/api/media/search/'))).toBe(false)
  })
})
