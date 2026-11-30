// tests/unit/features/crawler/library-volume-tiles.test.ts —— 板块库存 treemap / 抓取量胶囊柱
// 来源切换从 meta.sources 派生（value 用 canonical，label 走 sourceLabel）；图例只列有数据的来源；
// dashboard 的 by_source key 保持 UI 别名 sht（dashboard_service 的映射），只改 label。

import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'

import LibraryTile from '@/features/crawler/components/tasks/LibraryTile.vue'
import VolumeTile from '@/features/crawler/components/tasks/VolumeTile.vue'

const STOCK = [
  { name: '中文字幕', value: 49315 },
  { name: '亚洲有码', value: 147247 },
  { name: '国内成人', value: 82171 },
  { name: '亚洲无码', value: 57759 },
  { name: '三级写真', value: 19787 },
  { name: 'FC2', value: 17550 },
  { name: '欧美无码', value: 14992 },
  { name: 'MGS', value: 13448 },
]
const SOURCES = [
  { id: 'sehuatang', label: 'SHT' },
  { id: 'x1080x', label: 'X1080X' },
]

// jsdom 没有布局：只给指定类名的元素量出尺寸，其余仍是 0（组件按「没量到」处理）
function sizeOf(className: string, width: number, height: number): void {
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
    const w = this.classList.contains(className) ? width : 0
    const h = this.classList.contains(className) ? height : 0
    return { width: w, height: h, x: 0, y: 0, top: 0, left: 0, right: w, bottom: h, toJSON: () => ({}) } as DOMRect
  })
}
afterEach(() => {
  vi.restoreAllMocks()
})

describe('LibraryTile 板块库存', () => {
  it('总量带千分位；前 6 个板块按量降序，其余聚合成一块固定排最后', () => {
    const w = mount(LibraryTile, { props: { stock: STOCK, source: 'sehuatang', sources: SOURCES } })
    expect(w.get('[data-test="library-total"]').text()).toBe('402,269')
    const cells = w.findAll('[data-test="library-cell"]')
    expect(cells.map((c) => c.attributes('data-name'))).toEqual([
      '亚洲有码',
      '国内成人',
      '亚洲无码',
      '中文字幕',
      '三级写真',
      'FC2',
      '其余 2 个',
    ])
    expect(cells[6].attributes('title')).toContain('28,440')
  })

  it('不足 7 个板块时不出现「其余」', () => {
    const w = mount(LibraryTile, { props: { stock: STOCK.slice(0, 3), source: 'sehuatang', sources: SOURCES } })
    expect(w.findAll('[data-test="library-cell"]').map((c) => c.attributes('data-name'))).not.toContain('其余 0 个')
    expect(w.findAll('[data-test="library-cell"]')).toHaveLength(3)
  })

  it('桌面 1400 宽的库存格（约 285×92）放不下 7 块：减少块数让每块都横排写下名称，多出的并进「其余」', async () => {
    sizeOf('lb-map', 285, 92)
    const w = mount(LibraryTile, { props: { stock: STOCK, source: 'sehuatang', sources: SOURCES } })
    await nextTick()
    const cells = w.findAll('[data-test="library-cell"]')
    expect(cells.length).toBeLessThan(7)
    expect(cells.length).toBeGreaterThanOrEqual(3)
    for (const c of cells) expect(c.get('b').text()).toBe(c.attributes('data-name'))
    expect(w.find('.lb-cell.is-v').exists()).toBe(false)
    expect(cells[cells.length - 1].attributes('data-name')).toBe(`其余 ${STOCK.length - (cells.length - 1)} 个`)
  })

  it('库存格够大时仍放满 7 块', async () => {
    sizeOf('lb-map', 600, 300)
    const w = mount(LibraryTile, { props: { stock: STOCK, source: 'sehuatang', sources: SOURCES } })
    await nextTick()
    expect(w.findAll('[data-test="library-cell"]')).toHaveLength(7)
  })

  it('来源切换从 meta.sources 派生：value 用 canonical，label 用展示名，另有「全部」；当前项高亮', () => {
    const w = mount(LibraryTile, { props: { stock: STOCK, source: 'sehuatang', sources: SOURCES } })
    const btns = w.findAll('[data-test="db-source-switch"] button')
    expect(btns.map((b) => b.attributes('data-value'))).toEqual(['all', 'sehuatang', 'x1080x'])
    expect(btns.map((b) => b.text())).toEqual(['全部', 'SHT', 'X1080X'])
    expect(btns[1].attributes('aria-pressed')).toBe('true')
  })

  it('meta 还没加载时回退到已知来源', () => {
    const w = mount(LibraryTile, { props: { stock: [], source: 'sehuatang', sources: [] } })
    expect(w.findAll('[data-test="db-source-switch"] button').map((b) => b.attributes('data-value'))).toContain('sehuatang')
    expect(w.text()).toContain('暂无库存数据')
  })

  it('点来源发出 source', async () => {
    const w = mount(LibraryTile, { props: { stock: STOCK, source: 'sehuatang', sources: SOURCES } })
    await w.get('[data-test="db-source-switch"] button[data-value="x1080x"]').trigger('click')
    expect(w.emitted('source')?.[0]).toEqual(['x1080x'])
  })
})

describe('VolumeTile 抓取量', () => {
  const daily = [
    { date: '2026-10-25', total: 100, by_source: { sht: 70, t66y: 0, x1080x: 30 } },
    { date: '2026-10-26', total: 200, by_source: { sht: 150, t66y: 0, x1080x: 50 } },
  ]

  it('每桶一根胶囊柱，最新一桶点亮并标「今天」', () => {
    const w = mount(VolumeTile, { props: { daily, range: 'day' } })
    const cols = w.findAll('[data-test="volume-col"]')
    expect(cols).toHaveLength(2)
    expect(cols[1].classes()).toContain('now')
    expect(cols[1].text()).toContain('今天')
  })

  it('柱高按刻度上限换算，两来源分段堆叠', () => {
    const w = mount(VolumeTile, { props: { daily, range: 'day' } })
    const cols = w.findAll('[data-test="volume-col"]')
    const seg = (c: (typeof cols)[number], key: string) => c.get(`[data-src="${key}"]`).attributes('style') ?? ''
    expect(seg(cols[1], 'sht')).toContain('height: 75%')
    expect(seg(cols[1], 'x1080x')).toContain('height: 25%')
    expect(seg(cols[0], 'sht')).toContain('height: 35%')
  })

  it('图例只列有数据的来源（T66Y 全为 0 不显示）', () => {
    const legend = mount(VolumeTile, { props: { daily, range: 'day' } }).get('[data-test="volume-legend"]').text()
    expect(legend).toContain('SHT')
    expect(legend).toContain('X1080X')
    expect(legend).not.toContain('T66Y')
  })

  it('档位文案与后端分桶对齐，点选发出 range；月档最新一桶标「本月」', async () => {
    const w = mount(VolumeTile, { props: { daily, range: 'month' } })
    const btns = w.findAll('[data-test="volume-range"] button')
    expect(btns.map((b) => b.text())).toEqual(['14 天', '8 周', '6 个月'])
    expect(w.findAll('[data-test="volume-col"]')[1].text()).toContain('本月')
    await btns[0].trigger('click')
    expect(w.emitted('range')?.[0]).toEqual(['day'])
  })

  it('虚线是区间均值', () => {
    expect(mount(VolumeTile, { props: { daily, range: 'day' } }).get('[data-test="volume-avg"]').text()).toContain('150')
  })

  it('一次性回填巨峰被封顶，提示里保留真实值', () => {
    const big = Array.from({ length: 13 }, (_, i) => ({ date: `d${i}`, total: 150 + i, by_source: { sht: 150 + i } }))
    big.push({ date: 'spike', total: 9000, by_source: { sht: 9000 } })
    const cols = mount(VolumeTile, { props: { daily: big, range: 'day' } }).findAll('[data-test="volume-col"]')
    const spike = cols[cols.length - 1]
    expect(spike.classes()).toContain('capped')
    expect(spike.attributes('title')).toContain('9,000')
  })

  it('没有数据时给空态', () => {
    expect(mount(VolumeTile, { props: { daily: [], range: 'day' } }).text()).toContain('暂无抓取数据')
  })

  describe('横轴日期按实测宽度隔开标注，不让相邻日期粘在一起', () => {
    const days = Array.from({ length: 14 }, (_, i) => ({ date: `2026-10-${String(i + 10).padStart(2, '0')}`, total: 10 + i, by_source: { sht: 10 + i } }))
    const labeled = (w: ReturnType<typeof mount>) => w.findAll('[data-test="volume-col"]').filter((c) => c.find('.vt-x').exists())

    it('320 宽手机：14 根柱每槽约 14px，每 3 根标一个，最新一桶必标', async () => {
      sizeOf('vt-cols', 196, 120)
      const w = mount(VolumeTile, { props: { daily: days, range: 'day' } })
      await nextTick()
      const marks = labeled(w)
      expect(marks).toHaveLength(5)
      expect(marks[marks.length - 1].text()).toContain('今天')
    })

    it('宽屏每根都标', async () => {
      sizeOf('vt-cols', 900, 160)
      const w = mount(VolumeTile, { props: { daily: days, range: 'day' } })
      await nextTick()
      expect(labeled(w)).toHaveLength(14)
    })
  })
})
