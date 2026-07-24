import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { shallowMount } from '@vue/test-utils'
import { ApiClient } from '@/api/client'
import RapidPanel from '@/features/config/components/panels/RapidPanel.vue'
import RapidCapabilityStatus from '@/features/config/components/RapidCapabilityStatus.vue'

// config store 初始化时 useConfigApi() 会 inject ApiClient；pinia store 的 setup 跑在组件
// setup 上下文外，provide 拿不到，故直接 mock useApi 返回独立 client（本面板不发请求）。
vi.mock('@/composables/useApi', () => ({
  API_KEY: Symbol('ApiClient'),
  useApi: () => new ApiClient(),
}))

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
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('把上传 fallback 收敛成「仅秒传 / 秒传优先」两档模式', () => {
    const wrapper = mountPanel()

    const text = wrapper.text()
    expect(text).toContain('秒传模式')
    expect(text).toContain('仅秒传 · 省流量')
    expect(text).toContain('秒传优先 · 大文件问我')
  })

  it('使用只读 capability 状态替代可编辑白名单', () => {
    const wrapper = mountPanel()

    expect(wrapper.findComponent({ name: 'FieldList' }).exists()).toBe(false)
    expect(wrapper.text()).not.toContain(['动态 OpenList provider', '白名单'].join(' '))
    expect(wrapper.findComponent(RapidCapabilityStatus).exists()).toBe(true)
  })
})
