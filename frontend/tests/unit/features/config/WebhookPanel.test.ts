import { afterEach, describe, expect, it } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { nextTick } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfigStore } from '@/features/config/store'
import WebhookPanel from '@/features/config/components/panels/WebhookPanel.vue'

const cleanup: Array<() => void> = []
const defaults = {
  settings_webhook_secret: '',
  settings_webhook_allowed_ips: [],
  settings_webhook_trust_proxy: false,
  settings_webhook_trusted_proxy_ips: [],
}

async function mountPanel(values: Record<string, unknown> = {}) {
  const pinia = createPinia()
  const wrapper: VueWrapper = mount(WebhookPanel, {
    global: {
      plugins: [pinia],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { teleport: true },
    },
  })
  const store = useConfigStore(pinia)
  Object.assign(store.original, defaults, values)
  Object.assign(store.current, defaults, values)
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  await nextTick()
  return wrapper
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
