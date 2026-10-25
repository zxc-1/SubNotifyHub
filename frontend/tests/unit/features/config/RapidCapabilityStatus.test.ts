import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import RapidCapabilityStatus from '@/features/config/components/RapidCapabilityStatus.vue'

function mountWith(props: Record<string, unknown> = {}) {
  return mount(RapidCapabilityStatus, {
    props: {
      loading: false,
      result: null,
      unreachable: false,
      providers: [],
      configuredCount: 0,
      ...props,
    },
  })
}

describe('RapidCapabilityStatus', () => {
  it('显示来源配置状态，不把凭据已配置当作真实健康', () => {
    const providers = [
      {
        provider: 'quark_share',
        provider_id: 'quark',
        label: '夸克',
        configured: true,
        fields: ['cookie'],
      },
      {
        provider: 'uc_share',
        provider_id: 'uc',
        label: 'UC',
        configured: false,
        fields: ['cookie'],
      },
      {
        provider: '123_share',
        provider_id: 'pan123',
        label: '123云盘',
        configured: false,
        fields: ['access_token'],
      },
    ]
    const wrapper = mountWith({
      providers,
      configuredCount: 1,
      result: { mode: 'native', checked_at: '', providers },
    })
    expect(wrapper.findAll('.rapid-cap-name').map((node) => node.text())).toEqual([
      '夸克',
      'UC',
      '123云盘',
    ])
    expect(wrapper.findAll('.rapid-cap-badge').map((node) => node.text())).toEqual([
      '已配置 · 待验证',
      '未配置',
      '可匿名读取',
    ])
    expect(wrapper.text()).toContain('1/3 已配置')
    expect(wrapper.text()).toContain('实际读取能力会在浏览分享时验证')
    expect(wrapper.text()).not.toContain('可用')
    expect(wrapper.text()).not.toContain('PowerList')
  })

  it('刷新按钮点击时 emit refresh', async () => {
    const wrapper = mountWith()
    await wrapper.get('[aria-label="刷新来源状态"]').trigger('click')
    expect(wrapper.emitted('refresh')).toHaveLength(1)
  })

  it('请求失败提示重试，不要求旧 Base URL 或 Token', () => {
    const wrapper = mountWith({ unreachable: true })
    expect(wrapper.text()).toContain('来源状态读取失败')
    expect(wrapper.text()).not.toContain('Base URL')
    expect(wrapper.text()).not.toContain('Token')
  })

  it('loading 且无结果时展示读取中', () => {
    expect(mountWith({ loading: true }).text()).toContain('读取中')
  })
})
