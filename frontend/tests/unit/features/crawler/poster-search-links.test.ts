// tests/unit/features/crawler/poster-search-links.test.ts — 外部站搜索 chips
// 覆盖：number 优先/title 兜底、都无则不渲染、target/rel 安全属性。

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'

import PosterSearchLinks from '@/features/crawler/components/PosterSearchLinks.vue'

describe('PosterSearchLinks', () => {
  it('renders external search links with number first', () => {
    const wrapper = mount(PosterSearchLinks, {
      props: { number: 'SSIS-001', title: 'fallback title' },
    })
    const links = wrapper.findAll('a')
    expect(links.length).toBeGreaterThan(0)
    expect(links[0].attributes('href')).toContain(encodeURIComponent('SSIS-001'))
  })

  it('falls back to title when number is empty', () => {
    const wrapper = mount(PosterSearchLinks, {
      props: { number: '', title: '影片标题' },
    })
    const links = wrapper.findAll('a')
    expect(links.length).toBeGreaterThan(0)
    expect(links[0].attributes('href')).toContain(encodeURIComponent('影片标题'))
  })

  it('renders nothing when neither number nor title is present', () => {
    const wrapper = mount(PosterSearchLinks, {
      props: { number: '', title: '' },
    })
    expect(wrapper.findAll('a')).toHaveLength(0)
  })

  it('all links carry safe target and rel attributes', () => {
    const wrapper = mount(PosterSearchLinks, {
      props: { number: 'SSIS-001', title: '' },
    })
    const links = wrapper.findAll('a')
    expect(links.every((a) => a.attributes('target') === '_blank')).toBe(true)
    expect(links.every((a) => String(a.attributes('rel')).includes('noopener'))).toBe(true)
  })
})
