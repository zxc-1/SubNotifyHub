import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import RapidSourceGrid from '@/features/config/components/RapidSourceGrid.vue'
import type { RapidProviderCapability } from '@/features/rapid/types'

const providers: RapidProviderCapability[] = [
  {
    provider: 'quark_share',
    provider_id: 'quark',
    label: '夸克',
    configured: true,
    fields: ['cookie', 'temp_dir_id'],
  },
  {
    provider: 'uc_share',
    provider_id: 'uc',
    label: 'UC',
    configured: false,
    fields: ['cookie', 'temp_dir_id'],
  },
  {
    provider: '123_share',
    provider_id: 'pan123',
    label: '123云盘',
    configured: false,
    fields: ['access_token', 'auth_protocol'],
  },
]

function mountGrid(props: Record<string, unknown> = {}) {
  return mount(RapidSourceGrid, {
    props: { providers, loading: false, unreachable: false, ...props },
  })
}

describe('RapidSourceGrid', () => {
  it('每个来源一张卡片：品牌图标、名称、状态与所需凭据，不把已保存写成可用', () => {
    const wrapper = mountGrid()
    const cards = wrapper.findAll('.rapid-source-card')
    expect(cards).toHaveLength(3)
    expect(cards.map((c) => c.get('.rapid-source-name').text())).toEqual(['夸克', 'UC', '123云盘'])
    expect(cards.map((c) => c.get('.rapid-source-badge').text())).toEqual([
      '已配置',
      '未配置',
      '可匿名读取',
    ])
    expect(cards.map((c) => c.attributes('data-tone'))).toEqual(['saved', 'idle', 'anonymous'])
    expect(cards[0].get('.rapid-logo img').attributes('src')).toContain('quark')
    expect(cards[0].get('.rapid-source-needs').text()).toContain('账号 Cookie')
    expect(wrapper.text()).toContain('浏览分享时验证')
    expect(wrapper.text()).not.toContain('可用')
    expect(wrapper.text()).not.toContain('PowerList')
  })

  it('整卡是按钮：带可读名称，点击发出 select(provider_id)', async () => {
    const wrapper = mountGrid()
    const card = wrapper.findAll('button.rapid-source-card')[1]
    expect(card.attributes('aria-label')).toBe('配置 UC 来源凭据（未配置）')
    await card.trigger('click')
    expect(wrapper.emitted('select')).toEqual([['uc']])
  })

  it('首次读取显示骨架卡；刷新时保留已有卡片', () => {
    const first = mountGrid({ providers: [], loading: true })
    expect(first.findAll('.rapid-source-skeleton').length).toBeGreaterThan(0)
    expect(first.find('[aria-busy="true"]').exists()).toBe(true)

    const refreshing = mountGrid({ loading: true })
    expect(refreshing.findAll('.rapid-source-card')).toHaveLength(3)
    expect(refreshing.find('.rapid-source-skeleton').exists()).toBe(false)
  })

  it('读取失败显示重试，不提示旧 Base URL/Token', async () => {
    const wrapper = mountGrid({ providers: [], unreachable: true })
    expect(wrapper.text()).toContain('来源状态读取失败')
    expect(wrapper.text()).not.toContain('Base URL')
    expect(wrapper.text()).not.toContain('Token')
    await wrapper.get('button[data-action="retry"]').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
  })
})
