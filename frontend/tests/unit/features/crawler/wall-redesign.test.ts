// 海报墙重设计：按天分组、疏密切换、跳页、卡片氛围光、吸顶工具区
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { mount } from '@vue/test-utils'

import { groupPostersByDay } from '@/features/crawler/utils'
import CrawlerPager from '@/features/crawler/components/CrawlerPager.vue'
import PosterCard from '@/features/crawler/components/PosterCard.vue'
import { useWallDensity } from '@/features/crawler/useWallDensity'
import type { Poster } from '@/features/crawler/api'

const NOW = new Date(2026, 10, 7, 15, 0, 0).getTime()
const at = (y: number, m: number, d: number, h = 12) => new Date(y, m - 1, d, h).getTime()
const p = (id: string, ts: number | string): Poster => ({ id, title: id, cover: '', source: 's', ts: ts as number })

describe('groupPostersByDay', () => {
  it('按本地日期分组，保持原顺序；今天 / 昨天 / 本年日期带星期 / 跨年带年份', () => {
    const groups = groupPostersByDay(
      [p('a', at(2026, 11, 7, 9)), p('b', at(2026, 11, 7, 1)), p('c', at(2026, 11, 6, 23)), p('d', at(2026, 11, 2)), p('e', at(2025, 12, 31))],
      NOW,
    )
    expect(groups.map((g) => [g.label, g.items.map((x) => x.id)])).toEqual([
      ['今天', ['a', 'b']],
      ['昨天', ['c']],
      ['11月2日 周一', ['d']],
      ['2025年12月31日', ['e']],
    ])
    expect(groups.map((g) => [g.top, g.big, g.weekday])).toEqual([
      ['今天', '7', '周六'],
      ['昨天', '6', '周五'],
      ['11月', '2', '周一'],
      ['2025年12月', '31', '周三'],
    ])
  })

  it('秒级时间戳也认；没有时间的归到「时间未知」放最后', () => {
    const groups = groupPostersByDay([p('a', 0 as number), p('b', Math.floor(at(2026, 11, 7) / 1000)), p('c', 'bad')], NOW)
    expect(groups.map((g) => [g.label, g.items.map((x) => x.id)])).toEqual([
      ['今天', ['b']],
      ['时间未知', ['a', 'c']],
    ])
  })

  it('同一天被别的日期隔开时不合并（服务端按时间排序，出现说明排序不是按天）', () => {
    const groups = groupPostersByDay([p('a', at(2026, 11, 7)), p('b', at(2026, 11, 6)), p('c', at(2026, 11, 7))], NOW)
    expect(groups.map((g) => g.items.map((x) => x.id))).toEqual([['a'], ['b'], ['c']])
    expect(new Set(groups.map((g) => g.key)).size).toBe(3)
  })
})

describe('CrawlerPager 跳页', () => {
  it('页数多时出现跳页输入，回车跳到夹在范围内的页码', async () => {
    const w = mount(CrawlerPager, { props: { page: 3, totalPages: 155 } })
    const input = w.get('[data-test="pager-jump"]')
    await input.setValue('999')
    await input.trigger('keydown', { key: 'Enter' })
    await input.setValue('12')
    await input.trigger('keydown', { key: 'Enter' })
    await input.setValue('abc')
    await input.trigger('keydown', { key: 'Enter' })
    await input.setValue('3')
    await input.trigger('keydown', { key: 'Enter' })
    expect(w.emitted('go')).toEqual([[155], [12]])
    expect((input.element as HTMLInputElement).value).toBe('')
  })

  it('页数少时不显示跳页', () => {
    const w = mount(CrawlerPager, { props: { page: 1, totalPages: 5 } })
    expect(w.find('[data-test="pager-jump"]').exists()).toBe(false)
  })
})

describe('PosterCard 氛围光', () => {
  const base: Poster = { id: '1', title: 't', cover: '/admin/crawler/api/posters/1/cover?v=a"b', source: 's', ts: NOW }
  it('有封面时铺一层用同一张封面虚化的底光，引号被转义', () => {
    const glow = mount(PosterCard, { props: { poster: base } }).get('.poster-glow')
    expect(glow.attributes('style')).toContain('--cover: url("/admin/crawler/api/posters/1/cover?v=a%22b")')
    expect(glow.attributes('aria-hidden')).toBe('true')
  })
  it('没有封面不铺', () => {
    expect(mount(PosterCard, { props: { poster: { ...base, cover: '' } } }).find('.poster-glow').exists()).toBe(false)
  })
  it('站外地址不铺（封面一律走本地代理，站外直连会 403）', () => {
    expect(mount(PosterCard, { props: { poster: { ...base, cover: 'https://img.example/x.jpg' } } }).find('.poster-glow').exists()).toBe(false)
  })
})

describe('useWallDensity', () => {
  beforeEach(() => localStorage.clear())
  it('默认舒展，切换后记住', () => {
    const a = useWallDensity()
    expect(a.density.value).toBe('comfy')
    a.setDensity('compact')
    expect(localStorage.getItem('snh_crawler_wall_density')).toBe('compact')
    expect(useWallDensity().density.value).toBe('compact')
  })
  it('存的值不认识就回默认', () => {
    localStorage.setItem('snh_crawler_wall_density', 'huge')
    expect(useWallDensity().density.value).toBe('comfy')
  })
})

describe('PosterGrid 分组渲染', () => {
  const pagedPosters = ref<Poster[]>([])
  vi.doMock('@/features/crawler/store', () => ({ useCrawlerStore: () => ({ pagedPosters }) }))
  afterEach(() => vi.useRealTimers())

  it('网格连续：每天开头一张日历牌（日期 + 条数），卡片按顺序编号供依次入场', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(NOW)
    pagedPosters.value = [p('a', at(2026, 11, 7)), p('b', at(2026, 11, 7)), p('c', at(2026, 11, 6))]
    const PosterGrid = (await import('@/features/crawler/components/PosterGrid.vue')).default
    const w = mount(PosterGrid)
    const order = Array.from(w.get('#posterGrid').element.children).map((el) =>
      el.classList.contains('wall-day-tile') ? el.getAttribute('aria-label') : el.querySelector('.poster-card')?.getAttribute('data-id'),
    )
    expect(order).toEqual(['今天，2 条', 'a', 'b', '昨天，1 条', 'c'])
    expect(w.get('.wall-day-tile .wall-day-big').text()).toBe('7')
    expect(w.findAll('.wall-day-cell').map((c) => c.attributes('style'))).toEqual(['--i: 0;', '--i: 1;', '--i: 2;'])
  })

  it('只有今天那张是强调色', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(NOW)
    pagedPosters.value = [p('a', at(2026, 11, 7)), p('c', at(2026, 11, 6))]
    const PosterGrid = (await import('@/features/crawler/components/PosterGrid.vue')).default
    const tiles = mount(PosterGrid).findAll('.wall-day-tile')
    expect(tiles.map((t) => t.classes().includes('is-recent'))).toEqual([true, false])
  })

  it('一页跨太多天（老数据）时不放日历牌', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(NOW)
    pagedPosters.value = Array.from({ length: 8 }, (_, i) => p(`d${i}`, at(2026, 10, i + 1)))
    const PosterGrid = (await import('@/features/crawler/components/PosterGrid.vue')).default
    const w = mount(PosterGrid)
    expect(w.findAll('.wall-day-tile')).toHaveLength(0)
    expect(w.findAll('.poster-card')).toHaveLength(8)
  })

  it('compact 时网格带紧凑样式', async () => {
    pagedPosters.value = [p('a', NOW)]
    const PosterGrid = (await import('@/features/crawler/components/PosterGrid.vue')).default
    expect(mount(PosterGrid, { props: { density: 'compact' } }).get('#posterGrid').classes()).toContain('is-compact')
  })
})
