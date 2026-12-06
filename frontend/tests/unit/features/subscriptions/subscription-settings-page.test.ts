import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive, toRefs } from 'vue'
import { makeCapabilities } from '../../../fixtures/media/jobs'

const caps = reactive({
  status: 'available' as 'available' | 'unavailable' | 'loading',
  available: true,
  reason: null as string | null,
  subscriptionBackend: 'native' as 'native' | 'mediahelp' | null,
  data: makeCapabilities({
    search_sources: {
      pansou: { available: true, reason: null, actions: [] },
      manual: { available: true, reason: null, actions: [] },
      crawler: { available: false, reason: 'SOURCE_DISABLED', actions: [] },
    },
    source_providers: ['pan115', 'quark'],
  }),
})
const feature = reactive({ available: true, reason: null as string | null })
const capsLoad = vi.fn().mockResolvedValue(undefined)
const useFakeCaps = defineStore('caps-subscription-settings-page-test', () => ({
  ...toRefs(caps),
  load: capsLoad,
  refresh: capsLoad,
  feature: (name: string) =>
    name === 'subscriptions'
      ? { ...feature, actions: [] }
      : { available: true, reason: null, actions: [] },
}))
vi.mock('@/stores/mediaCapabilities', () => ({ useMediaCapabilities: () => useFakeCaps() }))

const { default: SubscriptionSettingsPage } =
  await import('@/features/subscriptions/settings/SubscriptionSettingsPage.vue')

// 表单另有单测；这里只看页面把能力表里的东西交给它、只读时说明
const FormStub = {
  props: ['sources', 'providers', 'readOnly'],
  template: `<div data-test="form">
    <span data-test="sources">{{ sources.map((s) => s.id + (s.available ? '' : '!')).join(',') }}</span>
    <span data-test="providers">{{ providers.join(',') }}</span>
    <span data-test="read-only-prop">{{ readOnly }}</span>
  </div>`,
}

let wrapper: VueWrapper | null = null
async function mountPage() {
  wrapper = mount(SubscriptionSettingsPage, {
    global: { stubs: { MediaShell: true, SettingsForm: FormStub } },
  })
  await flushPromises()
  return wrapper
}

describe('订阅设置页', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    Object.assign(caps, { status: 'available', available: true, subscriptionBackend: 'native' })
    Object.assign(feature, { available: true, reason: null })
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('把能力表的来源（去掉自选链接）和网盘交给表单', async () => {
    const w = await mountPage()
    expect(capsLoad).toHaveBeenCalled()
    expect(w.find('[data-test="sources"]').text()).toBe('pansou,crawler!')
    expect(w.find('[data-test="providers"]').text()).toBe('pan115,quark')
    expect(w.find('[data-test="read-only-prop"]').text()).toBe('false')
    expect(w.find('[data-test="read-only"]').exists()).toBe(false)
  })

  it('订阅还归 MediaHelp 管时只读，写明原因', async () => {
    caps.subscriptionBackend = 'mediahelp'
    const w = await mountPage()
    expect(w.find('[data-test="read-only"]').text()).toContain('订阅仍由 MediaHelp 管理')
    expect(w.find('[data-test="read-only-prop"]').text()).toBe('true')
  })

  it('原生后端不可用、订阅功能不可用时不显示表单', async () => {
    Object.assign(caps, { status: 'unavailable', available: false })
    const off = await mountPage()
    expect(off.find('[data-test="form"]').exists()).toBe(false)
    expect(off.text()).toContain('订阅')
    off.unmount()

    Object.assign(caps, { status: 'available', available: true })
    Object.assign(feature, { available: false, reason: 'SEARCH_NOT_CONFIGURED' })
    const w = await mountPage()
    expect(w.find('[data-test="feature-unavailable"]').exists()).toBe(true)
    expect(w.find('[data-test="form"]').exists()).toBe(false)
  })
})
