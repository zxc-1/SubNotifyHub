import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import RapidCapabilityStatus from '@/features/config/components/RapidCapabilityStatus.vue'
import type { RapidOpenListCapabilities, RapidProviderCapability } from '@/features/rapid/types'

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
  it('按 providers 渲染网格与状态徽章', () => {
    const providers: RapidProviderCapability[] = [
      { provider: 'quark_share', label: '夸克', status: 'ready', message: null },
      { provider: 'uc_share', label: 'UC', status: 'not_configured', message: null },
    ]
    const wrapper = mountWith({ result: discovered(providers), providers, readyCount: 1 })

    expect(wrapper.text()).toContain('夸克')
    expect(wrapper.text()).toContain('可用')
    expect(wrapper.text()).toContain('UC')
    expect(wrapper.text()).toContain('未配置')
    expect(wrapper.text()).toContain('1/2 可用')
  })

  it('刷新按钮点击时 emit refresh', async () => {
    const wrapper = mountWith()
    await wrapper.get('[aria-label="刷新 OpenList 能力"]').trigger('click')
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
