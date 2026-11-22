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

  it('uses the first clean number alias for comma-separated numbers', () => {
    const wrapper = mount(PosterSearchLinks, {
      props: { number: 'DASS-926,DASS-00926', title: 'fallback title' },
    })
    const hrefs = wrapper.findAll('a').map((a) => String(a.attributes('href') || ''))
    expect(hrefs.length).toBeGreaterThan(1)
    expect(hrefs.every((href) => href.includes('DASS-926'))).toBe(true)
    expect(hrefs.some((href) => href.includes('%2C') || href.includes(','))).toBe(false)
    expect(hrefs.some((href) => href.includes('DASS-00926'))).toBe(false)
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

  it('uses provided providers instead of defaults', () => {
    const wrapper = mount(PosterSearchLinks, {
      props: {
        number: 'SSIS-001',
        title: '',
        providers: [{ name: 'Custom', url: 'https://custom.test/find/%s' }],
      },
    })
    const links = wrapper.findAll('a')
    expect(links).toHaveLength(1)
    expect(links[0].text()).toContain('Custom')
    expect(links[0].attributes('href')).toBe(
      'https://custom.test/find/' + encodeURIComponent('SSIS-001'),
    )
  })

  it('falls back to default providers when providers prop is missing', () => {
    const wrapper = mount(PosterSearchLinks, {
      props: { number: 'SSIS-001', title: '' },
    })
    expect(wrapper.findAll('a').length).toBeGreaterThan(1)
  })

  it('renders nothing when providers prop is an empty array', () => {
    const wrapper = mount(PosterSearchLinks, {
      props: { number: 'SSIS-001', title: '', providers: [] },
    })
    expect(wrapper.findAll('a')).toHaveLength(0)
  })

  it('降级为一行文字链接：有番号时写「在其他站点查找」，只能按标题时写明「按标题查找」', () => {
    const byNumber = mount(PosterSearchLinks, { props: { number: 'SSIS-001', title: 'x' } })
    expect(byNumber.get('.poster-search-label').text()).toBe('在其他站点查找')
    expect(byNumber.findAll('a.poster-search-link').length).toBeGreaterThan(0)
    const byTitle = mount(PosterSearchLinks, { props: { number: '', title: '影片标题' } })
    expect(byTitle.get('.poster-search-label').text()).toBe('按标题查找')
  })

  it('drops a provider whose built url is unsafe', () => {
    const wrapper = mount(PosterSearchLinks, {
      props: {
        number: 'SSIS-001',
        title: '',
        providers: [
          { name: 'Bad', url: 'javascript:alert(%s)' },
          { name: 'Good', url: 'https://good.test/%s' },
        ],
      },
    })
    const links = wrapper.findAll('a')
    expect(links).toHaveLength(1)
    expect(links[0].text()).toContain('Good')
  })
})
