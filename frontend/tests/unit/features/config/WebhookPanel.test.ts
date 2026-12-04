import { afterEach, describe, expect, it } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { nextTick } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import type { WebhookProxyHint } from '@/features/config/api'
import { FIELD_REGISTRY } from '@/features/config/fieldRegistry'
import { useConfigStore } from '@/features/config/store'
import WebhookPanel from '@/features/config/components/panels/WebhookPanel.vue'

const cleanup: Array<() => void> = []
const defaults = {
  settings_webhook_secret: '',
  settings_webhook_allowed_ips: [],
  settings_webhook_trust_proxy: false,
  settings_webhook_trusted_proxy_ips: [],
  settings_metrics_token: '',
}

async function mountPanelWithStore(values: Record<string, unknown> = {}) {
  const pinia = createPinia()
  const wrapper: VueWrapper = mount(WebhookPanel, {
    global: {
      plugins: [pinia],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { teleport: true },
    },
  })
  const store = useConfigStore(pinia)
  for (const [key, value] of Object.entries({ ...defaults, ...values })) {
    store.original[key] = value
    store.current[key] = Array.isArray(value) ? value.slice() : value
  }
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  await nextTick()
  return { wrapper, store }
}

async function mountPanel(values: Record<string, unknown> = {}) {
  return (await mountPanelWithStore(values)).wrapper
}

afterEach(() => {
  cleanup.splice(0).forEach((dispose) => dispose())
})

describe('Webhook security panel', () => {
  it('says the secret can also travel in a request header', async () => {
    const wrapper = await mountPanel({ settings_webhook_secret: 'saved****secret' })
    const text = wrapper.text()

    expect(text).toContain('X-Webhook-Token')
    expect(text).toContain('Authorization: Bearer')
    expect(text).toContain('反向代理')
    expect(text).not.toContain('不读请求头')
  })

  it('keeps the query-string callback that Emby itself can send', async () => {
    const wrapper = await mountPanel({ settings_webhook_secret: 'saved****secret' })

    expect(wrapper.get('#webhook-callback').text()).toContain('/emby/webhook?token=')
  })
})

// 后端 api/metrics.py：没配 METRICS_TOKEN 时 /metrics 返回 403；配了只认 Authorization: Bearer
describe('Webhook 面板：/metrics 的 Token', () => {
  it('能在配置页填 METRICS_TOKEN，没填时说明接口是关着的', async () => {
    const wrapper = await mountPanel({ settings_metrics_token: '' })

    expect(wrapper.find('#settings_metrics_token').exists()).toBe(true)
    const card = wrapper.get('[data-card="metrics"]').text()
    expect(card).toContain('403')
    expect(card).toContain('Authorization: Bearer')
  })

  it('填了之后显示为开启，Token 字段按密钥处理（提交时不回显明文）', async () => {
    const wrapper = await mountPanel({ settings_metrics_token: 'prom****0001' })

    expect(wrapper.get('[data-card="metrics"]').attributes('data-on')).toBe('true')
    expect(FIELD_REGISTRY.settings_metrics_token).toMatchObject({
      group: 'settings',
      field: 'metrics_token',
      sensitive: true,
    })
  })
})

describe('Webhook 面板：防护等级只算格式对的 IP', () => {
  it('白名单里只有一条格式不对的：仍是完全开放，并说明有一条格式不对', async () => {
    const wrapper = await mountPanel({ settings_webhook_allowed_ips: ['300.1.1.1'] })
    const gate = wrapper.get('.wh-gate')

    expect(gate.attributes('data-on')).toBe('false')
    expect(gate.text()).toContain('不限')
    expect(gate.text()).toContain('1 条格式不对')
    expect(wrapper.text()).toContain('完全开放')
  })

  it('格式对的照常计数，格式不对的单独说明', async () => {
    const wrapper = await mountPanel({ settings_webhook_allowed_ips: ['10.0.0.0/8', 'bogus'] })
    const gate = wrapper.get('.wh-gate')

    expect(gate.attributes('data-on')).toBe('true')
    expect(gate.text()).toContain('1 条')
    expect(gate.text()).toContain('1 条格式不对')
    expect(wrapper.text()).toContain('只限制来源 IP')
  })
})

// 后端 core/webhook_security.py：私网来源带了代理头、但没配可信代理时记下来，GET 配置时在 settings.webhook_proxy_hint 返回
describe('Webhook 面板：反向代理没配可信的提示', () => {
  const HINT: WebhookProxyHint = {
    peer: '172.18.0.1',
    header: 'X-Forwarded-For',
    seen_at: '2026-10-30T12:36:12+08:00',
    reason: 'trust_disabled',
  }

  it('没有观察到时不显示', async () => {
    const wrapper = await mountPanel()
    expect(wrapper.find('[data-role="proxy-hint"]').exists()).toBe(false)
  })

  it('没打开「部署在反向代理后面」：点名来源和请求头，说明限流和白名单都按它算，并能一键填进可信代理', async () => {
    const { wrapper, store } = await mountPanelWithStore()
    store.webhookProxyHint = HINT
    await nextTick()

    const hint = wrapper.get('[data-role="proxy-hint"]')
    expect(hint.text()).toContain('172.18.0.1')
    expect(hint.text()).toContain('X-Forwarded-For')
    expect(hint.text()).toContain('登录限流')
    // 只是按「私网地址带代理头」推测的，不能说成确定在代理后面
    expect(hint.text()).toContain('推测')
    expect(hint.text()).not.toContain('看起来服务在反向代理后面')

    await hint.get('[data-action="trust-proxy-peer"]').trigger('click')
    expect(store.current.settings_webhook_trust_proxy).toBe(true)
    expect(store.current.settings_webhook_trusted_proxy_ips).toEqual(['172.18.0.1'])
  })

  it('开着但它不在可信列表里：一键加进去，不重复', async () => {
    const { wrapper, store } = await mountPanelWithStore({
      settings_webhook_trust_proxy: true,
      settings_webhook_trusted_proxy_ips: ['10.0.0.1'],
    })
    store.webhookProxyHint = { ...HINT, reason: 'peer_not_trusted' }
    await nextTick()

    await wrapper.get('[data-action="trust-proxy-peer"]').trigger('click')

    expect(store.current.settings_webhook_trusted_proxy_ips).toEqual(['10.0.0.1', '172.18.0.1'])
    // 表单里已经改好了：不再给按钮（免得重复加），提示保存后生效
    const hint = wrapper.get('[data-role="proxy-hint"]')
    expect(hint.find('[data-action="trust-proxy-peer"]').exists()).toBe(false)
    expect(hint.text()).toContain('保存后生效')
  })

  it('loadConfig 从 settings.webhook_proxy_hint 取出来', async () => {
    const { store } = await mountPanelWithStore()
    store.api.config.load = async () =>
      ({ config: { settings: { webhook_proxy_hint: HINT } } }) as never

    await store.loadConfig()

    expect(store.webhookProxyHint).toEqual(HINT)
  })
})
