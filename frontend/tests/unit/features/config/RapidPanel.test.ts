import { beforeEach, describe, expect, it, vi } from 'vitest'
import { shallowMount } from '@vue/test-utils'
import { setActivePinia, createPinia } from 'pinia'
import RapidPanel from '@/features/config/components/panels/RapidPanel.vue'
import RapidCapabilityStatus from '@/features/config/components/RapidCapabilityStatus.vue'

// 能力探测由 useOpenListCapability 在挂载时请求；mock rapid api 避免真实网络。
const capabilityGet = vi.fn()
vi.mock('@/features/rapid/api', () => ({
  useRapidApi: () => ({ capabilities: { get: capabilityGet } }),
}))

// 全局刷新订阅：config store 依赖 app store 的 onRefresh。
vi.mock('@/stores/app', () => ({
  useAppStore: () => ({ markSynced: vi.fn(), onRefresh: () => vi.fn() }),
}))

// config store 初始化会调 useConfigApi → useApi（需注入的 ApiClient）；mock 掉隔离网络与注入。
vi.mock('@/features/config/api', () => ({
  useConfigApi: () => ({
    load: vi.fn().mockResolvedValue({ values: {}, services: {} }),
    save: vi.fn(),
    tests: {},
  }),
}))

beforeEach(() => {
  setActivePinia(createPinia())
  capabilityGet.mockReset()
  capabilityGet.mockResolvedValue({ mode: 'legacy_create_probe', checked_at: '', providers: [] })
})

function mountPanel() {
  return shallowMount(RapidPanel, {
    global: {
      stubs: {
        RapidCapabilityStatus: {
          name: 'RapidCapabilityStatus',
          template: '<div data-test="rapid-capabilities" />',
        },
      },
    },
  })
}

describe('RapidPanel', () => {
  it('把上传 fallback 收敛成「仅秒传 / 秒传优先」两档模式', () => {
    const wrapper = mountPanel()

    // polish 版把 label 与 tag 拆成两段 span 渲染（label + tag），分别断言即可。
    const text = wrapper.text()
    expect(text).toContain('秒传模式')
    expect(text).toContain('仅秒传')
    expect(text).toContain('省流量')
    expect(text).toContain('秒传优先')
    expect(text).toContain('大文件问我')
  })

  it('使用只读 capability 状态替代可编辑白名单', () => {
    const wrapper = mountPanel()

    expect(wrapper.findComponent({ name: 'FieldList' }).exists()).toBe(false)
    expect(wrapper.text()).not.toContain(['动态 OpenList provider', '白名单'].join(' '))
    expect(wrapper.findComponent(RapidCapabilityStatus).exists()).toBe(true)
  })

  it('不再渲染「启用 Rapid 转存入口」总开关（功能默认开启，后端 NETDISK_RAPID_ENABLED 默认 true）', () => {
    const wrapper = mountPanel()
    expect(wrapper.text()).not.toContain('启用 Rapid 转存入口')
  })
})
