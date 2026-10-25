import { beforeEach, describe, expect, it, vi } from 'vitest'
import { shallowMount } from '@vue/test-utils'
import { setActivePinia, createPinia } from 'pinia'
import RapidPanel from '@/features/config/components/panels/RapidPanel.vue'
import RapidCapabilityStatus from '@/features/config/components/RapidCapabilityStatus.vue'

// 原生来源状态在挂载时读取；mock rapid API 隔离网络。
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
  capabilityGet.mockResolvedValue({ mode: 'native', checked_at: '', providers: [] })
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
  it('展示直接来源入库说明并保留批量参数', () => {
    const wrapper = mountPanel()

    const text = wrapper.text()
    expect(wrapper.findComponent({ name: 'PanelHeader' }).props('subtitle')).toBe(
      '直接读取分享 · 115 秒传 · 普通上传',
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

  it('提供来源凭据配置，目标 Cookie 使用既有 115 配置页', () => {
    const wrapper = mountPanel()
    expect(wrapper.findComponent({ name: 'RapidSourceCredentials' }).exists()).toBe(true)
    expect(wrapper.html()).not.toContain('cloud115_rapid_openlist_base_url')
    expect(wrapper.html()).not.toContain('cloud115_rapid_openlist_token')
    expect(wrapper.findComponent({ name: 'FieldSecret' }).exists()).toBe(false)
    expect(wrapper.text()).toContain('115 网盘配置页')
    expect(wrapper.text()).toContain('直接来源')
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
