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
  it('只展示 PowerList 统一入库配置，不再暴露旧哈希和 SDK 上传开关', () => {
    const wrapper = mountPanel()

    const text = wrapper.text()
    expect(wrapper.findComponent({ name: 'PanelHeader' }).props('subtitle')).toBe(
      'PowerList 入库 115 · 秒传加速 · 传输兜底',
    )
    expect(text).not.toContain('秒传模式')
    expect(text).not.toContain('流式计算 SHA1')
    expect(text).not.toContain('真实上传')
    expect(text).not.toContain('上传回退')
    expect(text).not.toContain('省流量')
    expect(text).not.toContain('大文件问我')
    expect(wrapper.html()).not.toContain('cloud115_rapid_allow_hybrid_hash')
    expect(wrapper.html()).not.toContain('cloud115_rapid_upload_fallback_enabled')
  })

  it('字段保留内部 ID 并使用 PowerList 用户文案', () => {
    const wrapper = mountPanel()
    const inputs = wrapper.findAllComponents({ name: 'FieldInput' })
    const baseUrl = inputs.find(
      (input) => input.props('id') === 'cloud115_rapid_openlist_base_url',
    )
    const token = wrapper.findComponent({ name: 'FieldSecret' })

    expect(baseUrl?.props()).toMatchObject({
      id: 'cloud115_rapid_openlist_base_url',
      label: 'PowerList Base URL',
      placeholder: 'https://powerlist.example.test',
    })
    expect(token.props()).toMatchObject({
      id: 'cloud115_rapid_openlist_token',
      label: 'PowerList Token',
      placeholder: 'PowerList API Token',
    })
    expect(wrapper.text()).toContain('PowerList（OpenList v4 兼容）')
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
