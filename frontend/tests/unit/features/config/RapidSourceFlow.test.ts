import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import RapidSourceFlow from '@/features/config/components/RapidSourceFlow.vue'
import type { RapidProviderCapability } from '@/features/rapid/types'

const providers: RapidProviderCapability[] = [
  {
    provider: 'quark_share',
    provider_id: 'quark',
    label: '夸克',
    configured: true,
    fields: ['cookie'],
  },
  {
    provider: 'baidu_share',
    provider_id: 'baidu',
    label: '百度',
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
const READY = { tone: 'ok', label: '已连接', ready: true } as const

function mountFlow(props: Record<string, unknown> = {}) {
  return mount(RapidSourceFlow, {
    props: { providers, loading: false, target: READY, ...props },
  })
}

describe('RapidSourceFlow', () => {
  it('三段链路：来源计数与计量条 → 秒传优先/普通上传兜底 → 115 目标状态', () => {
    const wrapper = mountFlow()
    const nodes = wrapper.findAll('.rapid-flow-node')
    expect(nodes).toHaveLength(3)
    expect(wrapper.findAll('.rapid-flow-link')).toHaveLength(2)

    expect(nodes[0].get('.rapid-flow-value').text()).toBe('2')
    expect(nodes[0].text()).toContain('/ 4 已配置')
    expect(nodes[0].findAll('.rapid-flow-meter i')).toHaveLength(4)
    expect(nodes[0].findAll('.rapid-flow-meter i.is-on')).toHaveLength(2)
    expect(nodes[0].text()).toContain('另有 1 个可匿名读取')

    expect(nodes[1].text()).toContain('秒传')
    expect(nodes[1].text()).toContain('普通上传')

    expect(nodes[2].attributes('data-tone')).toBe('ok')
    expect(nodes[2].get('.rapid-flow-value').text()).toBe('已连接')
  })

  it('115 未就绪时给出去配置入口，点击发出 configure-target', async () => {
    const wrapper = mountFlow({ target: { tone: 'warn', label: '未配置 Cookie', ready: false } })
    const target = wrapper.findAll('.rapid-flow-node')[2]
    expect(target.attributes('data-tone')).toBe('warn')
    const cta = target.get('button[data-action="configure-target"]')
    expect(cta.text()).toContain('去配置')
    await cta.trigger('click')
    expect(wrapper.emitted('configure-target')).toHaveLength(1)
  })

  it('读取中且无数据时计数显示占位，不出现 0/0', () => {
    const wrapper = mountFlow({ providers: [], loading: true })
    expect(wrapper.findAll('.rapid-flow-node')[0].get('.rapid-flow-value').text()).toBe('—')
    expect(wrapper.text()).not.toContain('0 / 0')
  })
})
