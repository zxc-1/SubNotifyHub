// tests/unit/features/crawler/crawler-seg.test.ts —— 分段控件（海报墙时间 / Emby、任务页档位与筛选）

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import CrawlerSeg from '@/features/crawler/components/CrawlerSeg.vue'

const OPTIONS = [
  { value: '24h', label: '24 小时' },
  { value: '7d', label: '7 天' },
  { value: 'all', label: '全部' },
]

describe('CrawlerSeg', () => {
  it('每个选项一个按钮，当前值带 on 与 aria-pressed=true', () => {
    const wrapper = mount(CrawlerSeg, { props: { modelValue: 'all', options: OPTIONS, label: '时间' } })
    const btns = wrapper.findAll('button')
    expect(btns.map((b) => b.text())).toEqual(['24 小时', '7 天', '全部'])
    expect(btns[2].classes()).toContain('on')
    expect(btns[2].attributes('aria-pressed')).toBe('true')
    expect(btns[0].attributes('aria-pressed')).toBe('false')
    expect(btns.map((b) => b.attributes('data-value'))).toEqual(['24h', '7d', 'all'])
  })

  it('点击发出 update:modelValue', async () => {
    const wrapper = mount(CrawlerSeg, { props: { modelValue: 'all', options: OPTIONS, label: '时间' } })
    await wrapper.findAll('button')[0].trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['24h'])
  })

  it('label 作为分组的可访问名称；prefix 显示为组内前缀文字', () => {
    const wrapper = mount(CrawlerSeg, {
      props: { modelValue: 'all', options: OPTIONS, label: 'Emby 入库状态', prefix: 'Emby' },
    })
    expect(wrapper.get('[role="group"]').attributes('aria-label')).toBe('Emby 入库状态')
    expect(wrapper.get('.seg-prefix').text()).toBe('Emby')
  })
})
