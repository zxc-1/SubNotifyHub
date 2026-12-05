import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import EpisodeMatrix from '@/features/subscriptions/components/EpisodeMatrix.vue'
import { buildMatrix, matrixCounts } from '@/features/subscriptions/episodeMatrix'
import { makeItem } from '../../../fixtures/media/subscriptions'

const items = [
  makeItem({ season: 1, episode: 1 }),
  makeItem({ season: 1, episode: 2, artifact_state: 'pending' }),
  makeItem({
    season: 1,
    episode: 3,
    acquisition_state: 'unknown',
    file_id: null,
    artifact_id: null,
  }),
  makeItem({
    season: 2,
    episode: 1,
    acquisition_state: 'wanted',
    file_id: null,
    artifact_id: null,
  }),
  makeItem({
    season: 2,
    episode: 2,
    acquisition_state: 'waiting',
    file_id: null,
    artifact_id: null,
    expected_air_at: '2026-12-20T00:00:00Z',
  }),
]
const selection = {
  mode: 'explicit',
  seasons: [1, 2],
  include_specials: false,
  episode_ranges: { '1': { min_episode: null, max_episode: null, exclude_episodes: [4] } },
}
const catalog = [
  { season_number: 0, name: '特别篇', episode_count: 3 },
  { season_number: 1, name: '第 1 季', episode_count: 5 },
  { season_number: 2, name: '第 2 季', episode_count: 2 },
  { season_number: 3, name: '第 3 季', episode_count: 10 },
]

describe('季集矩阵的数据', () => {
  it('有记录或选了的季各一行；集数取记录和 TMDB 里大的那个；没记录的按选集范围算缺失或不在范围', () => {
    const rows = buildMatrix(items, selection, catalog)
    expect(rows.map((r) => [r.season, r.name])).toEqual([
      [1, '第 1 季'],
      [2, '第 2 季'],
    ])
    expect(rows[0].cells.map((c) => c.state)).toEqual([
      'strm',
      'saved',
      'unknown',
      'excluded',
      'missing',
    ])
    expect(rows[1].cells.map((c) => c.state)).toEqual(['missing', 'waiting'])
    expect(rows[0].cells[0].item?.file_id).toBe('file_1')
    expect(rows[0].cells[4].item).toBeNull()
  })

  it('每季的计数同后端的进度：已保存的集 / 选了且已播出的集（还没播出、不在范围的不算）', () => {
    const rows = buildMatrix(items, selection, catalog)
    expect(rows.map((r) => [r.saved, r.wanted])).toEqual([
      [2, 4],
      [0, 1],
    ])
    // 文件核验过、只是 STRM 没生成，也算已保存
    const failed = buildMatrix(
      [makeItem({ artifact_state: 'failed' })],
      { mode: 'explicit', seasons: [1], include_specials: false },
      [],
    )
    expect([failed[0].saved, failed[0].wanted]).toEqual([1, 1])
  })

  it('没读到 TMDB 季列表时只按记录画；没选的季写成一句', () => {
    const rows = buildMatrix(items, selection, [])
    expect(rows[0].cells).toHaveLength(3)
    expect(rows[0].name).toBe('第 1 季')
    expect(
      buildMatrix(
        [makeItem({ season: 0, episode: 1 })],
        { mode: 'all', seasons: [], include_specials: true },
        [],
      )[0].name,
    ).toBe('特别篇')
  })

  it('选了但还没有记录的季（刚建、还没跑过）按 TMDB 集数画成缺失；季名用 TMDB 的', () => {
    const rows = buildMatrix([], { mode: 'explicit', seasons: [3], include_specials: false }, [
      { season_number: 3, name: '第三季：终章', episode_count: 4 },
    ])
    expect(rows.map((r) => r.name)).toEqual(['第三季：终章'])
    expect(rows[0].cells.map((c) => c.state)).toEqual(['missing', 'missing', 'missing', 'missing'])
  })

  it('图例按状态数格子', () => {
    const counts = matrixCounts(buildMatrix(items, selection, catalog))
    expect(counts).toEqual([
      { state: 'strm', label: '已有 STRM', count: 1 },
      { state: 'saved', label: '已保存', count: 1 },
      { state: 'unknown', label: '待核实', count: 1 },
      { state: 'waiting', label: '还没播出', count: 1 },
      { state: 'missing', label: '缺失', count: 2 },
      { state: 'excluded', label: '不在选集范围', count: 1 },
    ])
  })
})

describe('EpisodeMatrix', () => {
  it('一格一集，颜色按状态；点一格看这一集的记录；没选的季写在下面', async () => {
    const w = mount(EpisodeMatrix, { props: { items, selection, seasons: catalog } })
    const cells = w.findAll('[data-cell]')
    expect(cells.map((c) => c.attributes('data-cell'))).toEqual([
      '1-1',
      '1-2',
      '1-3',
      '1-4',
      '1-5',
      '2-1',
      '2-2',
    ])
    expect(cells[0].classes()).toContain('is-strm')
    expect(cells[0].attributes('aria-label')).toBe('第 1 季第 1 集：已有 STRM')
    await cells[0].trigger('click')
    const detail = w.find('[data-test="cell-detail"]')
    expect(detail.text()).toContain('S01E01')
    expect(detail.text()).toContain('file_1')
    expect(detail.text()).toContain('artifact_1')
    await cells[6].trigger('click')
    expect(w.find('[data-test="cell-detail"]').text()).toContain('预计')
    expect(w.find('[data-test="other-seasons"]').text()).toContain('特别篇、第 3 季')
    expect(w.find('[data-test="legend"]').text()).toContain('缺失 2')
    expect(w.find('[data-season-count="1"]').text()).toBe('已保存 2 / 4')
    expect(w.find('[data-season-count="2"]').text()).toBe('已保存 0 / 1')
  })

  it('一季全都还没播出时不写计数', () => {
    const waiting = [
      makeItem({
        season: 3,
        episode: 1,
        acquisition_state: 'waiting',
        file_id: null,
        artifact_id: null,
      }),
    ]
    const w = mount(EpisodeMatrix, {
      props: {
        items: waiting,
        selection: { mode: 'explicit', seasons: [3], include_specials: false },
        seasons: [],
      },
    })
    expect(w.find('[data-cell="3-1"]').exists()).toBe(true)
    expect(w.find('[data-season-count="3"]').exists()).toBe(false)
  })

  it('还没有任何记录时说明原因', () => {
    const w = mount(EpisodeMatrix, { props: { items: [], selection, seasons: [] } })
    expect(w.find('[data-test="matrix-empty"]').text()).toContain('还没有季集记录')
  })
})

describe('EpisodeMatrix 手机上横向滑的提示', () => {
  // jsdom 不排版：按格子个数假装每格 34px、一行能露出 clientWidth 那么宽
  const CELL = 34
  let visible = 340
  const scrollLeft = new WeakMap<Element, number>()
  const observers: ResizeObserverCallback[] = []
  beforeAll(() => {
    vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(function (
      this: HTMLElement,
    ) {
      return this.classList.contains('em-cells') ? this.children.length * CELL : 0
    })
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(function (
      this: HTMLElement,
    ) {
      return this.classList.contains('em-cells') ? visible : 0
    })
    vi.spyOn(Element.prototype, 'scrollLeft', 'get').mockImplementation(function (this: Element) {
      return scrollLeft.get(this) ?? 0
    })
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(cb: ResizeObserverCallback) {
          observers.push(cb)
        }
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    )
  })
  afterEach(() => {
    visible = 340
    observers.length = 0
  })
  afterAll(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  const longSeason = (count: number) =>
    Array.from({ length: count }, (_, i) => makeItem({ season: 2, episode: i + 1 }))
  const shortAndLong = [makeItem({ season: 1, episode: 1 }), ...longSeason(13)]
  const both = { mode: 'explicit', seasons: [1, 2], include_specials: false }
  const row = (w: ReturnType<typeof mount>, season: number) =>
    w.find(`[data-season-row="${season}"]`)

  it('一行放不下时，还能往哪边滑就在那边淡出；滑到头那边就收掉；放得下的行不淡出', async () => {
    const w = mount(EpisodeMatrix, { props: { items: shortAndLong, selection: both } })
    await w.vm.$nextTick()
    expect(row(w, 1).classes()).not.toContain('fade-end')
    expect(row(w, 2).classes()).toContain('fade-end')
    expect(row(w, 2).classes()).not.toContain('fade-start')

    scrollLeft.set(row(w, 2).element, 13 * CELL - visible)
    await row(w, 2).trigger('scroll')
    expect(row(w, 2).classes()).toContain('fade-start')
    expect(row(w, 2).classes()).not.toContain('fade-end')

    scrollLeft.set(row(w, 2).element, 40)
    await row(w, 2).trigger('scroll')
    expect(row(w, 2).classes()).toEqual(expect.arrayContaining(['fade-start', 'fade-end']))
  })

  it('集数变了、行变宽（转屏）都重新算', async () => {
    const w = mount(EpisodeMatrix, { props: { items: shortAndLong, selection: both } })
    await w.vm.$nextTick()
    expect(row(w, 2).classes()).toContain('fade-end')

    await w.setProps({ items: [makeItem({ season: 1, episode: 1 }), ...longSeason(6)] })
    expect(row(w, 2).classes()).not.toContain('fade-end')

    await w.setProps({ items: shortAndLong })
    expect(row(w, 2).classes()).toContain('fade-end')
    visible = 13 * CELL
    expect(observers.length).toBeGreaterThan(0)
    for (const cb of observers) cb([], {} as ResizeObserver)
    await w.vm.$nextTick()
    expect(row(w, 2).classes()).not.toContain('fade-end')
  })
})
