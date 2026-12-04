import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { defineComponent, h, nextTick } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfigStore } from '@/features/config/store'
import ForwardPanel from '@/features/config/components/panels/ForwardPanel.vue'
import ServiceRail from '@/features/config/components/ServiceRail.vue'
import DiffModal from '@/features/config/components/DiffModal.vue'
import { unflattenPayload } from '@/features/config/fieldRegistry'

const fetchMock = vi.fn<typeof fetch>()
const cleanup: Array<() => void> = []
const defaults = {
  forward_debug: false,
  forward_season_filter: false,
  forward_sub_cache_ttl: 600,
  forward_mediahelp_base: 'https://mediahelp.example.test',
  forward_mediahelp_username: 'sample-user',
  forward_mediahelp_password: '',
  forward_token: '',
  forward_allow_no_token: false,
  forward_allow_public_notify: false,
  forward_rex_session_ttl_days: 30,
  forward_rex_session_auto_renew: true,
}

function mountOptions() {
  const pinia = createPinia()
  return {
    pinia,
    global: {
      plugins: [pinia],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { teleport: true },
    },
  }
}

function configure(wrapper: VueWrapper, pinia: ReturnType<typeof createPinia>) {
  const store = useConfigStore(pinia)
  Object.assign(store.original, defaults)
  Object.assign(store.current, defaults)
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  return store
}

async function mountPanel(values: Record<string, unknown> = {}) {
  const { pinia, global } = mountOptions()
  const wrapper = mount(ForwardPanel, { global })
  const store = configure(wrapper, pinia)
  Object.assign(store.original, values)
  Object.assign(store.current, values)
  await nextTick()
  return { wrapper, store }
}

beforeEach(() => {
  localStorage.clear()
  fetchMock.mockReset()
  fetchMock.mockResolvedValue(
    new Response(JSON.stringify({ success: true, data: { ok: true } }), {
      headers: { 'Content-Type': 'application/json' },
    }),
  )
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  cleanup.splice(0).forEach((dispose) => dispose())
  window.history.replaceState({}, '', '/')
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Forward / Rex shared subscription panel', () => {
  it('shows each client entry at the current origin without inferring a proxy prefix', async () => {
    window.history.replaceState({}, '', '/nested/admin/config#forward')
    const { wrapper } = await mountPanel()

    expect(wrapper.get('h2').text()).toBe('Forward / Rex 订阅桥')
    expect(wrapper.attributes('data-panel')).toBe('forward')
    expect(wrapper.get('#forward-endpoint').text()).toBe(`${window.location.origin}/forward`)
    expect(wrapper.get('#rex-endpoint').text()).toBe(`${window.location.origin}/rex`)
    expect(wrapper.get('#rex-endpoint').text()).not.toContain('/nested/')
    expect(wrapper.text()).toContain('反向代理')
  })

  it('draws both clients and the upstream with their official app icons', async () => {
    const { wrapper } = await mountPanel()
    const brands = wrapper
      .findAll('.fwd-topo [data-brand]')
      .map((el) => el.attributes('data-brand'))

    expect(brands).toEqual(['forward', 'rex', 'mediahelp'])
  })

  it('explains the bound Rex account and session separately from Forward and callbacks', async () => {
    const { wrapper } = await mountPanel()
    const sections = wrapper.findAll('details')
    const rex = sections.find((section) => section.find('summary').text() === 'Rex 会话')

    expect(rex).toBeDefined()
    expect(rex!.text()).toContain('账号密码')
    expect(rex?.text()).toContain('MediaHelp 用户名')
    expect(rex?.text()).toContain('只绑定一个上游账号')
    expect(rex?.text()).toContain('自动签发 Bearer 会话')
    expect(rex?.text()).toContain('自动续期')
    expect(rex?.text()).toContain('剩余有效期不超过一半')
    expect(rex?.text()).toContain('已经过期的会话仍须重新登录')
    expect(rex?.text()).toContain('修改上游账号、地址或已保存密码后，请在 Rex 重新登录')
    expect(rex?.text()).toContain('不受 Forward 无 Token 或公开回调开关影响')
    expect(rex?.get('#forward_rex_session_ttl_days').attributes('min')).toBe('1')
    expect(rex?.get('#forward_rex_session_ttl_days').attributes('max')).toBe('365')
    expect(sections.some((section) => section.find('summary').text() === 'Forward 鉴权')).toBe(true)
    expect(
      sections.some((section) => section.find('summary').text() === 'MediaHelp 通知回调'),
    ).toBe(true)
  })

  it('saves Rex lifetime and renewal through the existing forward group', async () => {
    const { wrapper, store } = await mountPanel()
    const rex = wrapper
      .findAll('details')
      .find((section) => section.find('summary').text() === 'Rex 会话')!
    await rex.get('#forward_rex_session_ttl_days').setValue('7')
    const toggle = rex.get('[role="switch"]')
    expect(toggle.attributes('aria-checked')).toBe('true')
    await toggle.trigger('click')
    expect(store.current.forward_rex_session_auto_renew).toBe(false)
    expect(
      unflattenPayload({
        forward_rex_session_ttl_days: store.current.forward_rex_session_ttl_days,
        forward_rex_session_auto_renew: store.current.forward_rex_session_auto_renew,
      }),
    ).toEqual({ forward: { rex_session_ttl_days: 7, rex_session_auto_renew: false } })
    expect(store.dirtyByServiceMap.get('forward')).toBe(2)
  })

  it('keeps shared season and cache keys while explaining the whole-series default', async () => {
    const { wrapper, store } = await mountPanel()
    const toggle = wrapper
      .findAll('[role="switch"]')
      .find((button) => button.text().includes('启用季度过滤'))!

    expect(toggle.text()).toContain('关闭时按整部剧订阅')
    await toggle.trigger('click')
    expect(store.current.forward_season_filter).toBe(true)
    expect(toggle.attributes('aria-checked')).toBe('true')
    expect(wrapper.get('#forward_sub_cache_ttl').attributes('type')).toBe('number')
    expect(Object.keys(store.current).some((key) => key.startsWith('rex_'))).toBe(false)
  })

  it.each(['saved****token', 'new-forward-token'])(
    'does not claim anonymous Forward access when a token is configured (%s)',
    async (token) => {
      const { wrapper } = await mountPanel({ forward_token: token, forward_allow_no_token: true })

      expect(wrapper.find('.fwd-warn-pill').exists()).toBe(false)
      expect(wrapper.text()).not.toContain('鉴权已放开')
      expect(wrapper.text()).toContain('仅在未配置 Forward Token 时生效')
      expect(wrapper.text()).toContain('已配置时仍须提供 X-Forward-Token')
    },
  )

  it('keeps a saved Forward token configured when its edit field is cleared to leave it unchanged', async () => {
    const { wrapper } = await mountPanel({
      forward_token: 'saved****token',
      forward_allow_no_token: true,
    })
    await wrapper.get('#forward_token').setValue('')

    expect(wrapper.find('.fwd-warn-pill').exists()).toBe(false)
  })

  it('says Forward rejects every request when neither a token nor anonymous access is set', async () => {
    // 后端默认拒绝：没配 Token、也没打开「允许无 Token」时，/forward 一律 401。
    const { wrapper } = await mountPanel()
    const auth = wrapper
      .findAll('details')
      .find((section) => section.find('summary').text() === 'Forward 鉴权')!

    expect(wrapper.get('.fwd-client small').text()).toBe('未设置 Token，拒绝访问')
    expect(auth.text()).toContain('还没有设置 Forward Token：/forward 的请求都会返回 401')
    expect(auth.text()).toContain('默认关闭')
    expect(wrapper.find('.fwd-warn-pill').exists()).toBe(false)
  })

  it('drops the rejection note once a Forward token is saved', async () => {
    const { wrapper } = await mountPanel({ forward_token: 'saved****token' })

    expect(wrapper.get('.fwd-client small').text()).toBe('需 X-Forward-Token')
    expect(wrapper.text()).not.toContain('/forward 的请求都会返回 401')
  })

  it('limits the no-token warning to Forward when the token is absent', async () => {
    const { wrapper } = await mountPanel({ forward_allow_no_token: true })

    expect(wrapper.get('.fwd-warn-pill').text()).toBe('Forward 允许无 Token')
    expect(wrapper.text()).not.toContain('当前 Bridge 可被未鉴权请求调用')
    expect(wrapper.text()).toContain('Rex 仍须使用登录会话')
  })

  it('describes public callbacks conditionally without claiming either client has relaxed auth', async () => {
    const { wrapper } = await mountPanel({
      forward_token: 'saved****token',
      forward_allow_public_notify: true,
    })

    expect(wrapper.find('.fwd-warn-pill').exists()).toBe(false)
    const callback = wrapper
      .findAll('details')
      .find((section) => section.find('summary').text() === 'MediaHelp 通知回调')!
    expect(callback.text()).toContain('/notify/mediahelp')
    expect(callback.text()).toContain('仅在未配置 MediaHelp Token 时生效')
    expect(callback.text()).toContain('已配置时仍须校验 Token')
    expect(callback.text()).toContain('不控制 Forward / Rex 客户端鉴权')
    expect(callback.findAll('[role="switch"]')).toHaveLength(1)
  })

  it('tests only MediaHelp through the existing API and labels success as upstream connectivity', async () => {
    const { wrapper, store } = await mountPanel()
    await wrapper.get('#forward_mediahelp_password').setValue('test-only-password')
    const button = wrapper
      .findAll('button')
      .find((candidate) => candidate.text().includes('测试 MediaHelp'))!
    await button.trigger('click')
    await flushPromises()

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/admin/api/config/test/mediahelp')
    expect(init?.method).toBe('POST')
    expect(JSON.parse(String(init?.body))).toEqual({
      base: defaults.forward_mediahelp_base,
      username: defaults.forward_mediahelp_username,
      password: 'test-only-password',
    })
    expect(store.services.forward.status).toBe('ok')
    expect(wrapper.get('.svc-panel-actions .status-pill').text()).toContain('MediaHelp')
    expect(wrapper.get('.fwd-test-result').text()).toContain('MediaHelp 连接正常')
    expect(wrapper.text()).toContain('缺少上游 Token 时会先登录')
    expect(wrapper.text()).toContain('不验证 Rex 登录会话或 Telegram 消息送达')
  })

  it('renders the forward_enabled master switch in the header so it can be turned back on', async () => {
    const { wrapper, store } = await mountPanel({ forward_enabled: true })
    const master = wrapper.get('.svc-panel-head [role="switch"]')

    expect(master.attributes('aria-checked')).toBe('true')
    await master.trigger('click')
    expect(store.current.forward_enabled).toBe(false)
    expect(store.dirtyByServiceMap.get('forward')).toBe(1)
    expect(wrapper.text()).toContain('/forward/ping')
  })

  it('describes debug mode as exposing the sub-cache endpoint, not as extra logging', async () => {
    const { wrapper } = await mountPanel()
    const toggle = wrapper
      .findAll('[role="switch"]')
      .find((button) => button.text().includes('调试模式'))!

    expect(toggle.text()).toContain('/forward/debug/sub-cache')
    expect(toggle.text()).not.toContain('记录共享订阅流程的详细日志')
  })

  it('updates rail and change-preview names while preserving the forward group and secret masking', async () => {
    const { pinia, global } = mountOptions()
    const Fixture = defineComponent({
      setup: () => () => h('div', [h(ServiceRail), h(DiffModal, { open: true })]),
    })
    const wrapper = mount(Fixture, { global })
    const store = configure(wrapper, pinia)
    store.setField('forward_token', 'test-only-unrendered-secret')
    await nextTick()

    const tab = wrapper.get('[data-service="forward"]')
    expect(tab.text()).toContain('Forward / Rex 订阅桥')
    await tab.trigger('click')
    expect(store.activeService).toBe('forward')
    expect(wrapper.get('.diff-group-head').text()).toBe('Forward / Rex 订阅桥')
    expect(wrapper.text()).not.toContain('test-only-unrendered-secret')
    expect(wrapper.get('.diff-key').text()).toBe('token')
  })
})
