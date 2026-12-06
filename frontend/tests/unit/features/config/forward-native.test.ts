// Forward / Rex 面板在原生订阅后端下（capabilities.subscription_backend=native）：
// 客户端改用本项目的管理员账号登录（POST /api/v1/login/access-token），不再连 MediaHelp。
// 原有的说明句由 ForwardPanel.test.ts 锁着，这里只看原生模式多出来的说明和上游节点。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import ForwardPanel from '@/features/config/components/panels/ForwardPanel.vue'
import ServiceRail from '@/features/config/components/ServiceRail.vue'
import { useConfigStore } from '@/features/config/store'
import { makeCapabilities } from '../../../fixtures/media/jobs'
import { fail, ok, routeFetch, type Handler } from './native-fetch'

const fetchMock = vi.fn<typeof fetch>()
const cleanup: Array<() => void> = []
const values = {
  forward_mediahelp_base: 'https://mediahelp.example.test',
  forward_mediahelp_username: 'sample-user',
  forward_token: '',
  forward_allow_no_token: false,
}

async function mountPanel(capabilities: Handler) {
  const calls = routeFetch(fetchMock, { 'GET /api/media/capabilities': capabilities })
  const pinia = createPinia()
  const w = mount(ForwardPanel, {
    global: {
      plugins: [pinia],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { teleport: true },
    },
  })
  const store = useConfigStore(pinia)
  Object.assign(store.original, values)
  Object.assign(store.current, values)
  cleanup.push(() => {
    w.unmount()
    store.dispose()
  })
  await flushPromises()
  return { w, calls }
}

const section = (w: Awaited<ReturnType<typeof mountPanel>>['w'], title: string) =>
  w.findAll('details').find((d) => d.find('.cfg-section-name').text() === title)!

beforeEach(() => {
  localStorage.clear()
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => {
  cleanup.splice(0).forEach((dispose) => dispose())
  vi.unstubAllGlobals()
})

describe('Forward / Rex 面板：原生订阅后端', () => {
  it('写明客户端改用本项目的管理员账号登录、不再连 MediaHelp', async () => {
    const { w } = await mountPanel(() => ok(makeCapabilities()))
    const note = w.get('[data-role="native-mode"]')
    expect(note.text()).toContain('订阅现在归原生媒体后端管')
    expect(note.text()).toContain('本项目的管理员账号登录')
    expect(note.text()).toContain('POST /api/v1/login/access-token')
    expect(note.text()).toContain('不再连 MediaHelp')
    expect(note.text()).toContain('先在后台改掉初始密码')
    expect(note.text()).toContain('X-Forward-Token')
  })

  it('拓扑图的上游换成原生媒体后端；不再给 MediaHelp 的连接状态和测试按钮', async () => {
    const { w } = await mountPanel(() => ok(makeCapabilities()))
    const brands = w.findAll('.fwd-topo [data-brand]').map((el) => el.attributes('data-brand'))
    expect(brands).toEqual(['forward', 'rex'])
    expect(w.get('[data-role="native-upstream"]').text()).toContain('原生媒体后端')
    expect(w.find('[data-status-pill="forward"]').exists()).toBe(false)
    expect(w.findAll('button').some((b) => b.text().includes('测试 MediaHelp'))).toBe(false)
    expect(w.get('.svc-panel-head').text()).toContain('原生媒体后端')
  })

  it('上游 MediaHelp 分区收着，标明原生模式下用不到；Rex 会话写明用管理员账号', async () => {
    const { w } = await mountPanel(() => ok(makeCapabilities()))
    const upstream = section(w, '上游 MediaHelp')
    expect(upstream.attributes('open')).toBeUndefined()
    expect(upstream.get('summary').text()).toContain('原生模式下用不到')
    expect(upstream.text()).toContain('原生模式下 Forward 和 Rex 不连 MediaHelp，这里的设置用不到')
    expect(section(w, 'Rex 会话').text()).toContain(
      '原生模式下 Rex 用本项目的管理员账号登录，不用上面的 MediaHelp 账号',
    )
    // 缓存、季度过滤、调试接口在原生模式下照样生效（forward_bridge/sub_cache.py），只是没有上游账号了
    expect(w.get('.fwd-shared .cfg-section-desc').text()).toBe(
      'Forward 与 Rex 共用订阅缓存和季度设置。',
    )
  })

  it('订阅后端还是 MediaHelp、原生后端没部署或关着：面板和原来一样', async () => {
    const handlers: Handler[] = [
      () => ok(makeCapabilities({ subscription_backend: 'mediahelp' })),
      () => fail('NOT_FOUND', 'Not Found', 404),
      () => ok(makeCapabilities({ enabled: false })),
    ]
    for (const handler of handlers) {
      const { w, calls } = await mountPanel(handler)
      expect(calls.some((c) => c.path === '/api/media/capabilities')).toBe(true)
      expect(w.find('[data-role="native-mode"]').exists()).toBe(false)
      expect(w.find('[data-role="native-upstream"]').exists()).toBe(false)
      const brands = w.findAll('.fwd-topo [data-brand]').map((el) => el.attributes('data-brand'))
      expect(brands).toEqual(['forward', 'rex', 'mediahelp'])
      expect(w.findAll('button').some((b) => b.text().includes('测试 MediaHelp'))).toBe(true)
      expect(section(w, '上游 MediaHelp').get('summary').text()).toBe('上游 MediaHelp')
      expect(section(w, 'Rex 会话').text()).not.toContain('原生模式下')
      expect(w.get('.fwd-shared .cfg-section-desc').text()).toBe(
        'Forward 与 Rex 共用上游账号、订阅缓存和季度设置。',
      )
    }
  })
})

describe('左侧服务列表里 Forward / Rex 的副标题', () => {
  async function mountRail(capabilities: Handler) {
    routeFetch(fetchMock, { 'GET /api/media/capabilities': capabilities })
    const pinia = createPinia()
    const w = mount(ServiceRail, {
      global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } },
    })
    const store = useConfigStore(pinia)
    cleanup.push(() => {
      w.unmount()
      store.dispose()
    })
    await flushPromises()
    return (id: string) => w.get(`[data-service="${id}"] .svc-meta`).text()
  }

  it('原生订阅后端：和面板标题一样写原生媒体后端，不再写 MediaHelp；别的服务不变', async () => {
    const subtitle = await mountRail(() => ok(makeCapabilities()))
    expect(subtitle('forward')).toBe('共享订阅 · 原生媒体后端 · 客户端接入')
    expect(subtitle('emby')).toBe('媒体库 · 封面 · 首页')
    expect(subtitle('hdhive')).toBe('账号 · 自动签到')
  })

  it('订阅后端还是 MediaHelp、原生后端没部署或关着：照旧写 MediaHelp', async () => {
    const handlers: Handler[] = [
      () => ok(makeCapabilities({ subscription_backend: 'mediahelp' })),
      () => fail('NOT_FOUND', 'Not Found', 404),
      () => ok(makeCapabilities({ enabled: false })),
    ]
    for (const handler of handlers) {
      expect((await mountRail(handler))('forward')).toBe('共享订阅 · MediaHelp · 客户端接入')
    }
  })
})
