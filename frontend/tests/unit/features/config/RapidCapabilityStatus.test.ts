import { ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import { mount, shallowMount } from '@vue/test-utils'
import RapidCapabilityStatus from '@/features/config/components/RapidCapabilityStatus.vue'
import RapidPanel from '@/features/config/components/panels/RapidPanel.vue'
import type { RapidOpenListCapabilities, RapidProviderCapability } from '@/features/rapid/types'

vi.mock('@/features/config/store', () => ({
  useConfigStore: () => ({
    current: {
      cloud115_rapid_openlist_base_url: '',
      cloud115_rapid_openlist_token: '',
    },
  }),
}))

vi.mock('@/features/rapid/useOpenListCapability', () => ({
  useOpenListCapability: () => ({
    loading: ref(false),
    result: ref(null),
    unreachable: ref(false),
    isLegacy: ref(false),
    providers: ref([]),
    readyCount: ref(0),
    total: ref(0),
    load: vi.fn(),
    probe: vi.fn(),
    dispose: vi.fn(),
  }),
}))

// 组件已改为 props 驱动（探测逻辑移入 useOpenListCapability，见其独立测试）。
// 这里只验证「给定状态 → 正确渲染」与「刷新按钮 emit refresh」。

function discovered(providers: RapidProviderCapability[]): RapidOpenListCapabilities {
  return { mode: 'discovered', checked_at: '2026-07-12T00:00:00Z', providers }
}

function mountWith(props: Partial<InstanceType<typeof RapidCapabilityStatus>['$props']> = {}) {
  return mount(RapidCapabilityStatus, {
    props: {
      loading: false,
      result: null,
      unreachable: false,
      providers: [],
      readyCount: 0,
      ...props,
    },
  })
}

describe('RapidCapabilityStatus', () => {
  it('按稳定 provider ID 渲染九盘显示名与 PowerList 能力文案', () => {
    const providers: RapidProviderCapability[] = [
      { provider: 'quark_share', label: 'raw-1', status: 'ready', message: null },
      { provider: 'uc_share', label: 'raw-2', status: 'not_configured', message: null },
      { provider: 'baidu_share', label: 'raw-3', status: 'ready', message: null },
      { provider: '123_share', label: 'raw-4', status: 'ready', message: null },
      { provider: '189_share', label: 'raw-5', status: 'ready', message: null },
      { provider: 'thunder_share', label: 'raw-6', status: 'ready', message: null },
      { provider: 'pikpak_share', label: 'raw-7', status: 'ready', message: null },
      { provider: 'aliyun_share', label: 'raw-8', status: 'ready', message: null },
      { provider: 'guangya_share', label: 'raw-9', status: 'ready', message: null },
    ]
    const wrapper = mountWith({ result: discovered(providers), providers, readyCount: 8 })

    expect(wrapper.findAll('.rapid-cap-name').map((node) => node.text())).toEqual([
      '夸克',
      'UC',
      '百度',
      '123云盘',
      '天翼云盘',
      '迅雷',
      'PikPak',
      '阿里云盘',
      '光鸭网盘',
    ])
    expect(wrapper.text()).toContain('PowerList 能力')
    expect(wrapper.text()).toContain('8/9 可用')
    expect(wrapper.text()).not.toContain('raw-')
  })

  it('刷新按钮点击时 emit refresh', async () => {
    const wrapper = mountWith()
    await wrapper.get('[aria-label="刷新 PowerList 能力"]').trigger('click')
    expect(wrapper.emitted('refresh')).toHaveLength(1)
  })

  it('unreachable 展示连接失败且不渲染后端敏感 message', () => {
    const wrapper = mountWith({ unreachable: true })
    expect(wrapper.text()).toContain('连接失败')
    expect(wrapper.text()).not.toContain('secret')
  })

  it('legacy 模式展示按需验证提示', () => {
    const wrapper = mountWith({
      result: { mode: 'legacy_create_probe', checked_at: '', providers: [] },
    })
    expect(wrapper.text()).toContain('按需验证')
  })

  it('loading 且无结果时展示检测中', () => {
    const wrapper = mountWith({ loading: true })
    expect(wrapper.text()).toContain('检测中')
  })
})

describe('RapidPanel PowerList 产品合同', () => {
  it('保留既有 field ID 并显示 PowerList 兼容标题', () => {
    const wrapper = shallowMount(RapidPanel, {
      global: {
        stubs: {
          PanelHeader: {
            props: ['title', 'subtitle'],
            template: '<header>{{ title }} {{ subtitle }}<slot name="actions" /></header>',
          },
          FieldInput: {
            props: ['id'],
            template: '<input :id="id" />',
          },
          FieldSecret: {
            props: ['id'],
            template: '<input :id="id" />',
          },
          RapidCapabilityStatus: true,
        },
      },
    })

    expect(wrapper.text()).toContain('PowerList（OpenList v4 兼容）')
    expect(wrapper.find('#cloud115_rapid_openlist_base_url').exists()).toBe(true)
    expect(wrapper.find('#cloud115_rapid_openlist_token').exists()).toBe(true)
  })
})
