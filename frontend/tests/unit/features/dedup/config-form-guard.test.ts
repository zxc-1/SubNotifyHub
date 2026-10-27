// 监控配置表单：配置没加载成功时不允许保存。
// 回归：加载失败后表单静默回落为默认值（enabled:false, strategy:'notify'），
// 用户改一项再保存，会把其余字段的默认值一并写回后端，覆盖真实配置。

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, defineStore, setActivePinia } from 'pinia'
import { reactive } from 'vue'

const saveMonitorConfig = vi.fn().mockResolvedValue({ ok: true })
const loadMonitorConfig = vi.fn().mockResolvedValue(undefined)

const useFakeDedupStore = defineStore('dedup-config-form-test', () => {
  const monitor = reactive({
    config: null as null | { enabled: boolean; strategy: string; score_threshold: number },
    error: null as string | null,
  })
  return { monitor, saveMonitorConfig, loadMonitorConfig }
})

vi.mock('@/features/dedup/store', () => ({ useDedupStore: () => useFakeDedupStore() }))
vi.mock('@/composables/useToast', () => ({ useToast: () => ({ success: vi.fn(), error: vi.fn() }) }))
vi.mock('@/components/Icon.vue', () => ({ default: { template: '<span />' } }))
vi.mock('@/components/CardShell.vue', () => ({
  default: { template: '<section><slot name="title" /><slot name="actions" /><slot /></section>' },
}))

const { default: ConfigForm } = await import('@/features/dedup/components/ConfigForm.vue')

describe('Monitor ConfigForm 加载保护', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('配置未加载成功时禁用所有输入，改了也不能保存', async () => {
    const store = useFakeDedupStore()
    store.monitor.config = null
    store.monitor.error = '加载失败'
    const wrapper = mount(ConfigForm)

    const enabled = wrapper.find('#mc-enabled')
    expect((enabled.element as HTMLInputElement).disabled).toBe(true)
    expect(wrapper.find('[data-value="merge"]').attributes('disabled')).toBeDefined()

    await wrapper.find('[data-value="merge"]').trigger('click')
    const save = wrapper.find('#mc-save')
    expect((save.element as HTMLButtonElement).disabled).toBe(true)
    await save.trigger('click')
    expect(saveMonitorConfig).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('监控配置加载失败')
  })

  it('配置加载成功后可以正常编辑和保存', async () => {
    const store = useFakeDedupStore()
    store.monitor.config = { enabled: true, strategy: 'pending', score_threshold: 0.8 }
    const wrapper = mount(ConfigForm)
    await wrapper.vm.$nextTick()

    await wrapper.find('[data-value="merge"]').trigger('click')
    await wrapper.find('#mc-save').trigger('click')

    expect(saveMonitorConfig).toHaveBeenCalledWith(expect.objectContaining({ enabled: true, strategy: 'merge', score_threshold: 0.8 }))
  })
})
