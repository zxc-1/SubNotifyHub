// tests/unit/features/crawler/poster-card.test.ts —— 海报卡：图下信息 / 单角标 / 按需快投 / 可访问名称

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import PosterCard from '@/features/crawler/components/PosterCard.vue'
import type { Poster } from '@/features/crawler/api'

const basePoster: Poster = {
  id: '1',
  tid: '103190',
  title: '本地采集标题',
  cover: '/admin/crawler/api/posters/1/cover',
  source: 'sht',
  section: '高清中文字幕',
  status: 'new',
  ts: Date.now() - 3 * 3_600_000,
  number: 'SSIS-001',
  emby: false,
}

function mountCard(over: Partial<Poster> = {}) {
  return mount(PosterCard, { props: { poster: { ...basePoster, ...over } } })
}

describe('PosterCard 图下信息', () => {
  it('第一行是番号 + 紧凑相对时间，第二行是标题', () => {
    const wrapper = mountCard()
    expect(wrapper.get('.poster-num').text()).toBe('SSIS-001')
    expect(wrapper.get('.poster-age').text()).toBe('3 小时')
    expect(wrapper.get('.poster-title').text()).toBe('本地采集标题')
  })

  it('逗号双写 / 前导零番号收敛为一个干净主番号', () => {
    const wrapper = mountCard({ number: 'DASS-914, DASS-00914' })
    expect(wrapper.get('.poster-num').text()).toBe('DASS-914')
    expect(wrapper.text()).not.toContain('DASS-00914')
  })

  it('没有番号时第一行显示板块（弱化样式）', () => {
    const wrapper = mountCard({ number: '' })
    const head = wrapper.get('.poster-num')
    expect(head.text()).toBe('高清中文字幕')
    expect(head.classes()).toContain('is-kind')
  })

  it('标题剥离开头冗余的番号', () => {
    const wrapper = mountCard({ title: 'SSIS-001 [BT] 真实片名' })
    expect(wrapper.get('.poster-title').text()).toBe('真实片名')
  })
})

describe('PosterCard 角标（一张卡最多一个）', () => {
  it('新条目不打标', () => {
    expect(mountCard().find('.poster-pill').exists()).toBe(false)
  })

  it('已入库显示「已入库」，并优先于投递状态', () => {
    const pills = mountCard({ emby: true, status: 'failed' }).findAll('.poster-pill')
    expect(pills).toHaveLength(1)
    expect(pills[0].text()).toBe('已入库')
    expect(pills[0].classes()).toContain('is-lib')
  })

  it('投递中 / 投递失败 / 已投递各有对应角标', () => {
    expect(mountCard({ status: 'queued' }).get('.poster-pill').text()).toBe('投递中')
    expect(mountCard({ status: 'failed' }).get('.poster-pill').text()).toBe('投递失败')
    expect(mountCard({ status: 'delivered' }).get('.poster-pill').text()).toBe('已投递')
  })
})

describe('PosterCard 快投按钮', () => {
  it('可投递时出现；失败条目改为「重新投递」', () => {
    expect(mountCard().get('[data-act="deliver"]').attributes('aria-label')).toBe('投递')
    expect(mountCard({ status: 'failed' }).get('[data-act="deliver"]').attributes('aria-label')).toBe('重新投递')
  })

  it('已投递 / 投递中时不渲染（不再显示置灰按钮）', () => {
    expect(mountCard({ status: 'queued' }).find('[data-act="deliver"]').exists()).toBe(false)
    expect(mountCard({ status: 'delivered' }).find('[data-act="deliver"]').exists()).toBe(false)
  })

  it('点快投只发 deliver，不触发打开详情', async () => {
    const wrapper = mountCard()
    await wrapper.get('[data-act="deliver"]').trigger('click')
    expect(wrapper.emitted('deliver')?.[0]).toEqual(['1'])
    expect(wrapper.emitted('open')).toBeUndefined()
  })
})

describe('PosterCard 交互与可访问性', () => {
  it('点卡片打开详情', async () => {
    const wrapper = mountCard()
    await wrapper.get('.poster-hit').trigger('click')
    expect(wrapper.emitted('open')?.[0]).toEqual(['1'])
  })

  it('键盘 D 快投；不可投递时不发', async () => {
    const wrapper = mountCard()
    await wrapper.get('.poster-hit').trigger('keydown', { key: 'd' })
    expect(wrapper.emitted('deliver')?.[0]).toEqual(['1'])
    const done = mountCard({ status: 'delivered' })
    await done.get('.poster-hit').trigger('keydown', { key: 'd' })
    expect(done.emitted('deliver')).toBeUndefined()
  })

  it('封面走 PosterImage（referrerpolicy=no-referrer）', () => {
    expect(mountCard().get('img').attributes('referrerpolicy')).toBe('no-referrer')
  })

  it('可访问名称含番号、标题与来源展示名，不裸露 canonical id', () => {
    const wrapper = mountCard({ source: 'sehuatang' })
    const aria = wrapper.get('.poster-hit').attributes('aria-label')
    expect(aria).toContain('SSIS-001')
    expect(aria).toContain('本地采集标题')
    expect(aria).toContain('SHT')
    expect(wrapper.html()).not.toContain('sehuatang')
  })
})
