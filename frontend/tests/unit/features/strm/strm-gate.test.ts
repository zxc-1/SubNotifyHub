import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive, toRefs } from 'vue'

const caps = reactive({
  status: 'available' as 'available' | 'unavailable' | 'loading',
  available: true,
})
const strm = reactive({ available: true, reason: null as string | null })
const refresh = vi.fn().mockResolvedValue(undefined)
const useFakeCaps = defineStore('caps-strm-gate-test', () => ({
  ...toRefs(caps),
  load: vi.fn().mockResolvedValue(undefined),
  refresh,
  feature: (name: string) =>
    name === 'strm' ? { ...strm, actions: [] } : { available: true, reason: null, actions: [] },
}))
vi.mock('@/stores/mediaCapabilities', () => ({ useMediaCapabilities: () => useFakeCaps() }))

const { default: StrmGate } = await import('@/features/strm/components/StrmGate.vue')

let wrapper: VueWrapper | null = null
async function mountGate(props: Record<string, unknown> = {}) {
  wrapper = mount(StrmGate, {
    props,
    slots: { default: '<p data-test="content">内容</p>' },
    global: {
      stubs: { MediaShell: true, NativeUnavailable: { template: '<p data-test="native-off" />' } },
    },
  })
  await flushPromises()
  return wrapper
}

describe('STRM 页的外壳', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    Object.assign(caps, { status: 'available', available: true })
    Object.assign(strm, { available: true, reason: null })
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('STRM 可用时显示内容', async () => {
    const w = await mountGate()
    expect(w.find('[data-test="content"]').exists()).toBe(true)
  })

  it('STRM 不可用时整页写原因，可以重新检查', async () => {
    Object.assign(strm, { available: false, reason: 'MEDIA_KEY_MISSING' })
    const w = await mountGate()
    expect(w.find('[data-test="content"]').exists()).toBe(false)
    expect(w.find('[data-test="feature-unavailable"]').text()).toContain('密钥环缺失')
    await w.find('[data-test="feature-unavailable"] button').trigger('click')
    expect(refresh).toHaveBeenCalled()
  })

  it('设置页用的 soft：STRM 不可用时只提示原因，内容照常显示', async () => {
    Object.assign(strm, { available: false, reason: 'CREDENTIAL_UNAVAILABLE' })
    const w = await mountGate({ soft: true })
    expect(w.find('[data-test="content"]').exists()).toBe(true)
    expect(w.find('[data-test="feature-warning"]').text()).toContain('凭据不可用')
    Object.assign(strm, { available: true, reason: null })
    await flushPromises()
    expect(w.find('[data-test="feature-warning"]').exists()).toBe(false)
  })

  it('原生后端不可用、还在检查时各有说明', async () => {
    Object.assign(caps, { status: 'unavailable', available: false })
    const off = await mountGate()
    expect(off.find('[data-test="native-off"]').exists()).toBe(true)
    off.unmount()
    Object.assign(caps, { status: 'loading', available: false })
    const loading = await mountGate()
    expect(loading.text()).toContain('正在检查原生媒体后端')
  })
})
