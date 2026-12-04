// 数值字段的上下限必须和后端 Settings 的 Field(ge/le) 一致：
// 前端更严会挡住合法值，更松则保存时被严格重载拒绝、整体回滚。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { nextTick, type Component } from 'vue'
import { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'
import { useConfigStore } from '@/features/config/store'
import TelegramPanel from '@/features/config/components/panels/TelegramPanel.vue'
import NotifierPanel from '@/features/config/components/panels/NotifierPanel.vue'
import Cloud115Panel from '@/features/config/components/panels/Cloud115Panel.vue'

const cleanup: Array<() => void> = []

async function boundsOf(panel: Component, values: Record<string, unknown>, id: string) {
  const pinia = createPinia()
  const wrapper = mount(panel, {
    global: {
      plugins: [pinia],
      provide: { [API_KEY as symbol]: new ApiClient() },
      stubs: { teleport: true },
    },
  })
  const store = useConfigStore(pinia)
  Object.assign(store.original, values)
  Object.assign(store.current, values)
  await nextTick()
  cleanup.push(() => {
    wrapper.unmount()
    store.dispose()
  })
  const input = wrapper.get(`#${id}`)
  return { min: input.attributes('min'), max: input.attributes('max') }
}

beforeEach(() => {
  localStorage.clear()
  // 每次调用返回新的 Response：概览卡挂载时会读一次后台检查，body 只能读一次。
  vi.stubGlobal(
    'fetch',
    vi.fn<typeof fetch>().mockImplementation(
      async () =>
        new Response(JSON.stringify({ success: true, data: {} }), {
          headers: { 'Content-Type': 'application/json' },
        }),
    ),
  )
})

afterEach(() => {
  cleanup.splice(0).forEach((fn) => fn())
  vi.unstubAllGlobals()
})

describe('numeric bounds match backend Settings', () => {
  it('TG_BOT_POLL_TIMEOUT is 5–60', async () => {
    const values = { telegram_bot_mode: 'polling', telegram_poll_timeout: 25 }
    expect(await boundsOf(TelegramPanel, values, 'telegram_poll_timeout')).toEqual({
      min: '5',
      max: '60',
    })
  })

  it('NOTIFIER_CHANNEL_TIMEOUT_SEC allows 0 (no limit) up to 120', async () => {
    const values = { notifier_notifier_types: ['telegram', 'dummy'], notifier_notifier_timeout: 15 }
    expect(await boundsOf(NotifierPanel, values, 'notifier_notifier_timeout')).toEqual({
      min: '0',
      max: '120',
    })
  })

  it('NOTIFIER_RETRY_BACKOFF_MAX_SEC is capped at 3600', async () => {
    const values = { notifier_notifier_backoff_max: 60 }
    expect((await boundsOf(NotifierPanel, values, 'notifier_notifier_backoff_max')).max).toBe(
      '3600',
    )
  })

  it('DEDUP_MAX_SIZE has no floor: the backend accepts any int and ≤0 means unlimited', async () => {
    // 规则：只有后端真的校验的字段才带 min/max，这样「保存会失败」的提示永远成立。
    const values = { notifier_dedup_max_size: 5000 }
    expect((await boundsOf(NotifierPanel, values, 'notifier_dedup_max_size')).min).toBeUndefined()
  })

  it('CLOUD115_DUP_WINDOW_MINUTES allows 0 (disabled)', async () => {
    const values = { cloud115_dup_mode: 'window', cloud115_dup_window: 10 }
    expect((await boundsOf(Cloud115Panel, values, 'cloud115_dup_window')).min).toBe('0')
  })
})
