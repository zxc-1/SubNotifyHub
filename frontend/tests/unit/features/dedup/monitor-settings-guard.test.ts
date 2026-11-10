// 监控设置抽屉：配置没加载成功时不允许保存。
// 回归：加载失败后表单静默回落为默认值（enabled:false, strategy:'notify'），
// 用户改一项再保存，会把其余字段的默认值一并写回后端，覆盖真实配置。

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive } from 'vue'

const saveMonitorConfig = vi.fn().mockResolvedValue({ ok: true })
const loadMonitorConfig = vi.fn().mockResolvedValue(undefined)

const useFakeDedupStore = defineStore('dedup-monitor-settings-test', () => {
  const monitor = reactive({
    config: null as null | { enabled: boolean; strategy: string; score_threshold: number },
    configError: null as string | null,
  })
  return { monitor, saveMonitorConfig, loadMonitorConfig }
})

vi.mock('@/features/dedup/store', () => ({ useDedupStore: () => useFakeDedupStore() }))
vi.mock('@/composables/useToast', () => ({ useToast: () => ({ success: vi.fn(), error: vi.fn() }) }))

const { default: MonitorSettingsDrawer } = await import('@/features/dedup/components/MonitorSettingsDrawer.vue')

// 挂到 document 上：真实页面里抽屉 Teleport 到 body；脱离文档的 radio / checkbox 点击后不会派发 change（HTML 规范），v-model 收不到
let wrapper: VueWrapper | null = null
const mountOpen = () => {
  wrapper = mount(MonitorSettingsDrawer, { props: { open: true }, attachTo: document.body, global: { stubs: { teleport: true } } })
  return wrapper
}

describe('MonitorSettingsDrawer 加载保护', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('配置未加载成功时禁用所有输入，改了也不能保存', async () => {
    const store = useFakeDedupStore()
    store.monitor.config = null
    store.monitor.configError = '加载失败'
    const wrapper = mountOpen()

    const enabled = wrapper.find('#mc-enabled')
    expect((enabled.element as HTMLInputElement).disabled).toBe(true)
    expect(wrapper.find('[data-value="merge"]').attributes('disabled')).toBeDefined()

    await wrapper.find('[data-value="merge"]').trigger('click')
    const save = wrapper.find('#mc-save')
    expect((save.element as HTMLButtonElement).disabled).toBe(true)
    await save.trigger('click')
    expect(saveMonitorConfig).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('监控设置加载失败')
  })

  it('配置加载成功后可以正常编辑和保存', async () => {
    const store = useFakeDedupStore()
    store.monitor.config = { enabled: true, strategy: 'pending', score_threshold: 0.8 }
    const wrapper = mountOpen()
    await wrapper.vm.$nextTick()

    await wrapper.find('[data-value="merge"]').trigger('click')
    await wrapper.find('#mc-save').trigger('click')

    expect(saveMonitorConfig).toHaveBeenCalledWith(expect.objectContaining({ enabled: true, strategy: 'merge', score_threshold: 0.8 }))
  })

  it('推荐阈值只在「仅通知」下生效：其他策略提示暂不生效', async () => {
    const store = useFakeDedupStore()
    store.monitor.config = { enabled: true, strategy: 'notify', score_threshold: 0.8 }
    const wrapper = mountOpen()
    await wrapper.vm.$nextTick()

    expect(wrapper.find('#mc-th-text').text()).toBe('8 分')
    expect(wrapper.find('.ms-th-idle').exists()).toBe(false)

    await wrapper.find('[data-value="pending"]').trigger('click')
    expect(wrapper.find('.ms-th-idle').text()).toContain('暂不生效')
  })
})
