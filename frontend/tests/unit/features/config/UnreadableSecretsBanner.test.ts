// .env 里有解不开的密文（密钥文件丢了或对不上）：配置页 GET 返回 unreadable_secrets（只有键名和原因）。
// 这些值在页面上显示为空，看着像没配置过；横幅说明是解不开、哪些功能会失败、怎么恢复。
import { afterEach, describe, expect, it } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfigStore } from '@/features/config/store'
import UnreadableSecretsBanner from '@/features/config/components/UnreadableSecretsBanner.vue'

const KEY_MISSING = '密钥文件不存在：/data/.env.key'

const cleanup: Array<() => void> = []

afterEach(() => {
  cleanup.splice(0).forEach((fn) => fn())
})

async function mountBanner(entries: Array<Record<string, unknown>>) {
  const pinia = createPinia()
  const wrapper: VueWrapper = mount(UnreadableSecretsBanner, {
    global: { plugins: [pinia], provide: { [API_KEY as symbol]: new ApiClient() } },
  })
  const store = useConfigStore(pinia)
  store.unreadableSecrets = entries as typeof store.unreadableSecrets
  await flushPromises()
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  return { wrapper, store }
}

describe('UnreadableSecretsBanner', () => {
  it('都解得开时不显示', async () => {
    const { wrapper } = await mountBanner([])
    expect(wrapper.find('[data-role="unreadable-secrets"]').exists()).toBe(false)
  })

  it('列出解不开的项和原因，说明会按没配置处理、怎么恢复', async () => {
    const { wrapper } = await mountBanner([
      {
        env_key: 'MEDIAHELP_LOGIN_PASSWORD',
        group: 'forward',
        field: 'mediahelp_password',
        reason: KEY_MISSING,
      },
      {
        env_key: 'HDHIVE_ACCOUNTS',
        group: 'hdhive',
        field: 'hdhive_accounts',
        reason: KEY_MISSING,
      },
    ])
    const text = wrapper.get('[data-role="unreadable-secrets"]').text()

    expect(text).toContain('2 项')
    expect(text).toContain('MediaHelp 密码')
    expect(text).toContain('HDHive 账号')
    // 原因都一样时只说一次
    expect(text.split(KEY_MISSING)).toHaveLength(2)
    expect(text).toContain('按没配置处理')
    expect(text).toContain('恢复密钥文件')
    // 两项都在页面上：一起重新填写后保存即可
    expect(text).toContain('一起重新填写')
    expect(text).toContain('drop-unreadable')
  })

  it('不在配置页上的值（如自动刷新的 Token）：只能用工具删掉，之后自动重新获取', async () => {
    const { wrapper } = await mountBanner([
      { env_key: 'MEDIAHELP_TOKEN', group: null, field: null, reason: KEY_MISSING },
    ])
    const banner = wrapper.get('[data-role="unreadable-secrets"]')

    expect(banner.text()).toContain('MEDIAHELP_TOKEN')
    expect(banner.text()).toContain('drop-unreadable')
    expect(banner.text()).not.toContain('一起重新填写')
    expect(banner.find('[data-action="reveal-unreadable"]').exists()).toBe(false)
  })

  it('只有一项解不开：重新填这一项保存就行，不说「一起」', async () => {
    const { wrapper } = await mountBanner([
      { env_key: 'TMDB_API_KEY', group: 'settings', field: 'tmdb_api_key', reason: KEY_MISSING },
    ])
    const text = wrapper.get('[data-role="unreadable-secrets"]').text()

    expect(text).toContain('重新填写这一项')
    expect(text).not.toContain('一起重新填写')
    expect(text).not.toContain('只改其中一项会被拒绝')
    expect(text).toContain('drop-unreadable')
  })

  it('点「去填写」切到对应的面板', async () => {
    const { wrapper, store } = await mountBanner([
      {
        env_key: 'MEDIAHELP_LOGIN_PASSWORD',
        group: 'forward',
        field: 'mediahelp_password',
        reason: KEY_MISSING,
      },
    ])

    await wrapper.get('[data-action="reveal-unreadable"]').trigger('click')
    await flushPromises()

    expect(store.activeService).toBe('forward')
  })
})

describe('store.loadConfig 带回 unreadable_secrets', () => {
  it('从配置快照里取出来，横幅跟着变；没有时是空数组', async () => {
    // store 要在组件里建（useConfigApi 靠 inject 拿 ApiClient）
    const { wrapper, store } = await mountBanner([])
    const entry = {
      env_key: 'TG_BOT_TOKEN',
      group: 'telegram',
      field: 'bot_token',
      reason: KEY_MISSING,
    }
    let snapshot: Record<string, unknown> = { config: {}, unreadable_secrets: [entry] }
    store.api.config.load = async () => snapshot as never

    await store.loadConfig()
    await flushPromises()
    expect(store.unreadableSecrets).toEqual([entry])
    expect(wrapper.get('[data-role="unreadable-secrets"]').text()).toContain('Telegram Bot Token')

    snapshot = { config: {} }
    await store.loadConfig()
    await flushPromises()
    expect(store.unreadableSecrets).toEqual([])
    expect(wrapper.find('[data-role="unreadable-secrets"]').exists()).toBe(false)
  })
})
