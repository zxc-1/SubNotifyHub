import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { setActivePinia, createPinia } from 'pinia'
import RapidPanel from '@/features/config/components/panels/RapidPanel.vue'
import { useConfigStore } from '@/features/config/store'
import type { RapidProviderCapability } from '@/features/rapid/types'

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
  useConfigApi: () => ({ config: { load: vi.fn(), save: vi.fn() }, tests: {} }),
}))

const providers: RapidProviderCapability[] = [
  {
    provider: 'quark_share',
    provider_id: 'quark',
    label: '夸克',
    configured: true,
    fields: ['cookie'],
  },
  { provider: 'uc_share', provider_id: 'uc', label: 'UC', configured: false, fields: ['cookie'] },
  {
    provider: '123_share',
    provider_id: 'pan123',
    label: '123云盘',
    configured: false,
    fields: ['access_token'],
  },
]

// 抽屉单测另有覆盖；这里只验证面板把选中来源交给抽屉、保存后刷新状态。
const DrawerStub = {
  name: 'RapidSourceDrawer',
  props: ['open', 'provider'],
  emits: ['close', 'saved'],
  template:
    '<div data-test="drawer" :data-open="String(open)" :data-provider="provider?.provider_id ?? \'\'" />',
}

beforeEach(() => {
  localStorage.clear()
  setActivePinia(createPinia())
  capabilityGet.mockReset()
  capabilityGet.mockResolvedValue({ mode: 'native', checked_at: '', providers })
})

async function mountPanel(cookie = 'UID=1****abcd') {
  const store = useConfigStore()
  Object.assign(store.original, { cloud115_cookie: cookie })
  Object.assign(store.current, { cloud115_cookie: cookie })
  const wrapper = mount(RapidPanel, { global: { stubs: { RapidSourceDrawer: DrawerStub } } })
  await flushPromises()
  return { store, wrapper }
}

describe('RapidPanel', () => {
  it('保留直接来源副标题，不渲染 OpenList/Hybrid 字段与总开关', async () => {
    const { wrapper } = await mountPanel()
    expect(wrapper.findComponent({ name: 'PanelHeader' }).props('subtitle')).toBe(
      '直接读取分享 · 115 秒传 · 普通上传',
    )
    const html = wrapper.html()
    for (const removed of [
      'cloud115_rapid_openlist_base_url',
      'cloud115_rapid_openlist_token',
      'cloud115_rapid_allow_hybrid_hash',
      'cloud115_rapid_upload_fallback_enabled',
    ]) {
      expect(html).not.toContain(removed)
    }
    const text = wrapper.text()
    for (const removed of [
      '启用 Rapid 转存入口',
      '秒传模式',
      '流式计算 SHA1',
      '上传回退',
      'PowerList',
    ]) {
      expect(text).not.toContain(removed)
    }
    expect(wrapper.findComponent({ name: 'FieldList' }).exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'FieldSecret' }).exists()).toBe(false)
  })

  it('挂载即读取来源状态：链路总览 + 来源卡片 + 运行参数，计数只出现一次', async () => {
    const { wrapper } = await mountPanel()
    expect(capabilityGet).toHaveBeenCalledTimes(1)
    expect(wrapper.find('.rapid-flow').exists()).toBe(true)
    expect(wrapper.findAll('.rapid-source-card')).toHaveLength(3)
    expect(wrapper.find('[data-tuning="concurrency"]').exists()).toBe(true)
    expect(wrapper.findAll('.rapid-flow-value')[0].text()).toBe('1')
    // 头部只放刷新动作，不再重复「x/y 已配置」胶囊。
    expect(wrapper.get('.svc-panel-actions').text()).not.toMatch(/\d\s*\/\s*\d/)
  })

  it('点击来源卡片打开对应抽屉；保存后关闭并重新读取状态', async () => {
    const { wrapper } = await mountPanel()
    const drawer = () => wrapper.get('[data-test="drawer"]')
    expect(drawer().attributes('data-open')).toBe('false')

    await wrapper.findAll('.rapid-source-card')[1].trigger('click')
    expect(drawer().attributes('data-open')).toBe('true')
    expect(drawer().attributes('data-provider')).toBe('uc')

    wrapper.findComponent({ name: 'RapidSourceDrawer' }).vm.$emit('saved', 'uc')
    wrapper.findComponent({ name: 'RapidSourceDrawer' }).vm.$emit('close')
    await flushPromises()
    expect(capabilityGet).toHaveBeenCalledTimes(2)
    expect(capabilityGet.mock.lastCall?.[0]).toBe(true)
    expect(drawer().attributes('data-open')).toBe('false')
  })

  it('115 目标以已保存的 Cookie 判定，未配置时可跳到 115 网盘配置', async () => {
    const { store, wrapper } = await mountPanel('')
    store.setField('cloud115_cookie', 'pasted-but-unsaved')
    await flushPromises()
    const target = wrapper.findAll('.rapid-flow-node')[2]
    expect(target.attributes('data-tone')).toBe('warn')
    expect(target.text()).toContain('未配置 Cookie')

    await target.get('button[data-action="configure-target"]').trigger('click')
    expect(store.activeService).toBe('cloud115')
  })

  it('115 健康检查结果叠加到目标状态', async () => {
    const { store, wrapper } = await mountPanel()
    store.setServiceState('cloud115', { status: 'ok', latency_ms: 120 })
    await flushPromises()
    expect(wrapper.findAll('.rapid-flow-node')[2].text()).toContain('已连接')
  })

  it('头部刷新与读取失败重试都会强制刷新来源状态', async () => {
    capabilityGet.mockRejectedValueOnce(new Error('boom'))
    const { wrapper } = await mountPanel()
    expect(wrapper.text()).toContain('来源状态读取失败')

    await wrapper.get('button[data-action="retry"]').trigger('click')
    await flushPromises()
    expect(capabilityGet.mock.lastCall?.[0]).toBe(true)
    expect(wrapper.findAll('.rapid-source-card')).toHaveLength(3)

    await wrapper.get('button[data-action="refresh-sources"]').trigger('click')
    await flushPromises()
    expect(capabilityGet).toHaveBeenCalledTimes(3)
  })
})
