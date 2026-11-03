// tests/unit/features/crawler/poster-grid.test.ts —— 海报网格：骨架占位与卡片事件转发

import { describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { mount } from '@vue/test-utils'

const pagedPosters = ref([
  { id: 'a', title: 'A', cover: '', source: 'sht', ts: Date.now(), status: 'new', number: 'AAA-001' },
  { id: 'b', title: 'B', cover: '', source: 'sht', ts: Date.now(), status: 'new', number: 'BBB-002' },
])

vi.mock('@/features/crawler/store', () => ({
  useCrawlerStore: () => ({ pagedPosters }),
}))

const PosterGrid = (await import('@/features/crawler/components/PosterGrid.vue')).default

describe('PosterGrid', () => {
  it('skeleton 模式渲染占位卡（不带 .poster-card，避免被当成真实海报计数）', () => {
    const wrapper = mount(PosterGrid, { props: { skeleton: true } })
    expect(wrapper.findAll('.poster-skel').length).toBeGreaterThanOrEqual(7)
    expect(wrapper.findAll('.poster-card')).toHaveLength(0)
    expect(wrapper.get('#posterGrid').attributes('aria-busy')).toBe('true')
  })

  it('正常模式按当前页渲染海报卡，并转发 open / deliver', async () => {
    const wrapper = mount(PosterGrid)
    const cards = wrapper.findAll('.poster-card')
    expect(cards).toHaveLength(2)
    await cards[1].get('.poster-hit').trigger('click')
    await cards[0].get('[data-act="deliver"]').trigger('click')
    expect(wrapper.emitted('open')?.[0]).toEqual(['b'])
    expect(wrapper.emitted('deliver')?.[0]).toEqual(['a'])
  })
})
