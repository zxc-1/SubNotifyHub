// 发现榜单页：按类型分组的榜单卡（封面拼条 · 前三名 · 抓取信息）、一键订阅 / 取消订阅（只管默认会话）、页首说明、全局提示。
// 只 mock 网络（API）、toast / confirm、页头外壳、添加弹窗与条目抽屉；store 与榜单卡用真实实现。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { enableAutoUnmount, flushPromises, mount, RouterLinkStub, type VueWrapper } from '@vue/test-utils'
import { reactive } from 'vue'
import { TimeoutError } from '@/api/errors'
import type { HotlistListPayload, SnapshotItem, Subscription } from '@/features/hotlist/api'

const api = {
  fetchList: vi.fn(),
  addSubscription: vi.fn(),
  deleteSubscription: vi.fn(),
  patchSubscription: vi.fn(),
  backfillNext: vi.fn(),
  fetchDefaultRules: vi.fn(),
  saveDefaultRules: vi.fn(),
}
const toast = { success: vi.fn(), error: vi.fn(), warn: vi.fn(), info: vi.fn() }
const confirm = vi.fn()

vi.mock('@/features/hotlist/api', () => ({ useHotlistApi: () => api }))
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
vi.mock('@/composables/useConfirm', () => ({ useConfirm: () => ({ confirm }) }))
vi.mock('@/stores/app', () => ({ useAppStore: () => ({ markSynced: vi.fn(), onRefresh: vi.fn(() => vi.fn()) }) }))
vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: reactive({ connected: true, degraded: false }),
    subscribe: vi.fn(() => vi.fn()),
    unsubscribe: vi.fn(),
    onDegradedChange: vi.fn(() => vi.fn()),
  }),
}))
vi.mock('@/features/media/components/MediaShell.vue', () => ({ default: { template: '<header><slot name="actions" /><slot name="stats" /></header>' } }))
vi.mock('@/features/hotlist/components/AddSubModal.vue', () => ({
  default: { name: 'AddSubModal', props: ['open', 'prefChatId', 'defaultRules', 'subs', 'submitting'], template: '<div />' },
}))
vi.mock('@/features/hotlist/components/ItemsDrawer.vue', () => ({
  default: { name: 'ItemsDrawer', props: ['open', 'title', 'listKey', 'snapshot'], template: '<div />' },
}))

const BuiltinsPage = (await import('@/features/hotlist/BuiltinsPage.vue')).default

const now = Date.now() / 1000
const RATINGS = [9.1, 7.2, null, 8.4, 6.1, 8.8, 7.7, 5.9]
const items = (n: number, prefix = '片'): SnapshotItem[] =>
  Array.from({ length: n }, (_, i) => ({ title: `${prefix}${i + 1}`, rank: i + 1, rating: RATINGS[i % RATINGS.length] ?? undefined, cover: `https://img.test/${prefix}${i + 1}.jpg` }))
const B = (key: string, title: string) => ({ key, title, url: `https://m.douban.com/subject_collection/${key}` })
const S = (list_key: string, chat_id = 123): Subscription => ({ chat_id, list_key, filters: {} })

function payload(extra: Partial<HotlistListPayload> = {}): HotlistListPayload {
  return {
    builtins: [
      B('movie_real_time_hotest', '实时热门电影'),
      B('tv_real_time_hotest', '实时热门电视'),
      B('subject_real_time_hotest', '实时热门书影音'),
      B('movie_weekly_best', '一周口碑电影榜'),
      B('show_chinese_best_weekly', '一周国内口碑综艺榜'),
      B('book_top250', '豆瓣读书 Top250'),
    ],
    // 一周口碑电影榜订在默认会话；实时热门电视只订在一个群组里
    subscriptions: [S('movie_weekly_best'), S('tv_real_time_hotest', -1002901)],
    snapshots: {
      movie_real_time_hotest: { list_key: 'movie_real_time_hotest', last_success_ts: now - 240, last_items: items(20) },
      subject_real_time_hotest: { list_key: 'subject_real_time_hotest', last_success_ts: now - 7200, last_items: items(3, '书') },
      movie_weekly_best: { list_key: 'movie_weekly_best', last_success_ts: now - 600, last_items: items(10, '周') },
      show_chinese_best_weekly: { list_key: 'show_chinese_best_weekly', last_success_ts: now - 600, last_items: items(10, '综') },
      tv_real_time_hotest: {
        list_key: 'tv_real_time_hotest',
        last_success_ts: now - 172800,
        last_error_ts: now - 1500,
        last_error_reason: 'fetch_exception',
        last_error_detail: 'HTTP 403',
        last_items: items(8, '剧'),
      },
    },
    ignores: {},
    pref_chat_id: 123,
    default_rules: { min_rating: 7.5 },
    ...extra,
  }
}

async function render(data: HotlistListPayload = payload()): Promise<VueWrapper> {
  api.fetchList.mockResolvedValue(data)
  const w = mount(BuiltinsPage, { global: { stubs: { RouterLink: RouterLinkStub } } })
  await flushPromises()
  return w
}
const card = (w: VueWrapper, key: string) => w.get(`.builtin-card[data-key="${key}"]`)
const btn = (w: VueWrapper, key: string, text: string) => card(w, key).findAll('button').find((b) => b.text() === text)

enableAutoUnmount(afterEach)

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

describe('发现榜单页', () => {
  it('按电影 / 剧集 / 综艺 / 综合与图书分组，组内保持后端顺序；list_key 只进 title', async () => {
    const w = await render()
    const groups = w.findAll('.bp-group')
    expect(groups.map((g) => g.attributes('data-group'))).toEqual(['movie', 'tv', 'show', 'mixed'])
    expect(groups.map((g) => g.get('.bp-group-label').text())).toEqual(['电影', '剧集', '综艺', '综合与图书'])
    expect(groups.map((g) => g.get('.bp-group-count').text())).toEqual(['2', '1', '1', '2'])
    expect(groups[3].findAll('.builtin-card').map((c) => c.attributes('data-key'))).toEqual(['subject_real_time_hotest', 'book_top250'])
    const name = card(w, 'movie_real_time_hotest').get('.bc-name')
    expect(name.text()).toBe('实时热门电影')
    expect(name.attributes('title')).toContain('movie_real_time_hotest')
    expect(card(w, 'movie_real_time_hotest').text()).not.toContain('movie_real_time_hotest')
  })

  it('榜单卡：前 5 张封面拼条、前三名（排名 · 片名 · 分级评分）、抓到前几名与更新时间；点封面打开条目抽屉', async () => {
    const w = await render()
    const c = card(w, 'movie_real_time_hotest')
    const imgs = c.findAll('.bc-cover img:not(.bc-cover-bg)')
    expect(imgs.map((i) => i.attributes('src'))).toEqual([1, 2, 3, 4, 5].map((n) => `https://img.test/片${n}.jpg`))
    // 豆瓣封面带 Referer 会被拒
    expect(imgs.every((i) => i.attributes('referrerpolicy') === 'no-referrer')).toBe(true)
    const rows = c.findAll('.bc-top li')
    expect(rows.map((r) => r.get('.bc-top-rank').text())).toEqual(['1', '2', '3'])
    expect(rows.map((r) => r.get('.bc-top-name').text())).toEqual(['片1', '片2', '片3'])
    expect(rows[0].get('.m-rating').text()).toBe('9.1')
    expect(rows[0].get('.m-rating').classes()).toContain('is-hi')
    expect(rows[1].get('.m-rating').classes()).toContain('is-mid')
    expect(rows[2].find('.m-rating').exists()).toBe(false)
    expect(rows[2].get('.bc-top-unrated').text()).toBe('—')
    expect(c.get('.bc-meta').text()).toBe('前 20 名 · 更新于 4 分钟前')

    await c.get('.bc-cover').trigger('click')
    const drawer = w.getComponent({ name: 'ItemsDrawer' })
    expect(drawer.props('open')).toBe(true)
    expect(drawer.props('title')).toBe('实时热门电影')
    expect(drawer.props('listKey')).toBe('movie_real_time_hotest')
    expect(drawer.props('snapshot')?.last_items).toHaveLength(20)
  })

  it('封面可用键盘打开；只有三条的榜单不缺格（占位补齐 5 格），没有条目的榜单封面不可点', async () => {
    const w = await render()
    const empty = card(w, 'book_top250')
    expect(empty.get('.bc-cover').attributes('role')).toBeUndefined()
    expect(empty.get('.bc-cover').attributes('tabindex')).toBeUndefined()
    expect(empty.findAll('.bc-cover .m-poster.is-empty')).toHaveLength(5)
    expect(empty.find('.bc-top').exists()).toBe(false)
    expect(empty.get('.bc-meta').text()).toBe('还没抓到条目，抓到后这里自动显示')
    await empty.get('.bc-cover').trigger('click')
    expect(w.getComponent({ name: 'ItemsDrawer' }).props('open')).toBe(false)

    const cover = card(w, 'subject_real_time_hotest').get('.bc-cover')
    expect(cover.attributes('role')).toBe('button')
    expect(cover.attributes('aria-label')).toBe('查看「实时热门书影音」前 3 名')
    expect(cover.findAll('.m-poster')).toHaveLength(5)
    expect(cover.findAll('.m-poster.is-empty')).toHaveLength(2)
    await cover.trigger('keydown', { key: 'Enter' })
    const drawer = w.getComponent({ name: 'ItemsDrawer' })
    expect(drawer.props('open')).toBe(true)
    expect(drawer.props('listKey')).toBe('subject_real_time_hotest')
  })

  it('最近一次抓取失败时卡上说明，下面仍是上次成功的快照', async () => {
    const w = await render()
    const c = card(w, 'tv_real_time_hotest')
    expect(c.get('.bc-err').text()).toBe('最近一次抓取失败 · 请求出错')
    expect(c.get('.bc-err').attributes('title')).toBe('HTTP 403')
    expect(c.get('.bc-meta').text()).toBe('前 8 名 · 更新于 2 天前')
    expect(card(w, 'movie_real_time_hotest').find('.bc-err').exists()).toBe(false)
  })

  it('「已订阅」只看默认会话：订在群组里的榜单仍显示「订阅」', async () => {
    const w = await render()
    expect(w.findAll('.bc-status').map((s) => s.text())).toEqual(['已订阅'])
    expect(card(w, 'movie_weekly_best').classes()).toContain('is-subscribed')
    expect(btn(w, 'movie_weekly_best', '取消订阅')).toBeTruthy()
    expect(btn(w, 'movie_weekly_best', '订阅')).toBeUndefined()
    expect(card(w, 'tv_real_time_hotest').classes()).not.toContain('is-subscribed')
    expect(btn(w, 'tv_real_time_hotest', '订阅')).toBeTruthy()
    const douban = card(w, 'movie_real_time_hotest').get('a.bc-douban')
    expect(douban.attributes('href')).toBe('https://m.douban.com/subject_collection/movie_real_time_hotest')
    expect(douban.attributes('target')).toBe('_blank')
    expect(douban.attributes('rel')).toContain('noopener')
  })

  it('一键订阅：只发后端读的字段、复制一份默认规则；进行中只锁这一张卡，成功后提示并刷新', async () => {
    const w = await render()
    let resolve!: (v: unknown) => void
    api.addSubscription.mockReturnValueOnce(new Promise((r) => (resolve = r)))
    await btn(w, 'movie_real_time_hotest', '订阅')!.trigger('click')
    expect(api.addSubscription).toHaveBeenCalledWith({
      chat_id: 123,
      list_key: 'movie_real_time_hotest',
      url: 'https://m.douban.com/subject_collection/movie_real_time_hotest',
      filters: { auto_rules: { min_rating: 7.5 }, notify_new_items: true },
    })
    const pending = btn(w, 'movie_real_time_hotest', '订阅中…')!
    expect(pending.attributes('disabled')).toBeDefined()
    expect(btn(w, 'subject_real_time_hotest', '订阅')!.attributes('disabled')).toBeUndefined()

    resolve({})
    await flushPromises()
    expect(toast.success).toHaveBeenCalledWith('订阅成功')
    expect(api.fetchList).toHaveBeenCalledTimes(2)
  })

  it('没有默认规则时不带 filters；订阅失败提示原因、不刷新', async () => {
    const w = await render(payload({ default_rules: {} }))
    api.addSubscription.mockRejectedValueOnce(new Error('该会话已订阅'))
    await btn(w, 'book_top250', '订阅')!.trigger('click')
    await flushPromises()
    expect(api.addSubscription).toHaveBeenCalledWith({ chat_id: 123, list_key: 'book_top250', url: 'https://m.douban.com/subject_collection/book_top250' })
    expect(toast.error).toHaveBeenCalledWith('订阅失败：该会话已订阅')
    expect(api.fetchList).toHaveBeenCalledTimes(1)
  })

  it('取消订阅先确认，只删默认会话那一条', async () => {
    const w = await render()
    confirm.mockResolvedValueOnce(false)
    await btn(w, 'movie_weekly_best', '取消订阅')!.trigger('click')
    await flushPromises()
    expect(api.deleteSubscription).not.toHaveBeenCalled()

    confirm.mockResolvedValueOnce(true)
    api.deleteSubscription.mockResolvedValueOnce({})
    await btn(w, 'movie_weekly_best', '取消订阅')!.trigger('click')
    await flushPromises()
    const opts = confirm.mock.calls[1][0]
    expect(opts).toMatchObject({ title: '取消订阅', okText: '取消订阅', danger: true })
    expect(opts.message).toContain('一周口碑电影榜')
    expect(opts.message).toContain('默认会话')
    expect(opts.message).toContain('MediaHelp 订阅不受影响')
    expect(api.deleteSubscription).toHaveBeenCalledWith(123, 'movie_weekly_best')
    expect(toast.success).toHaveBeenCalledWith('已取消订阅')
    expect(api.fetchList).toHaveBeenCalledTimes(2)
  })

  it('没有默认会话（TG_CHAT_ID 未设置）时提示，订阅按钮置灰', async () => {
    const w = await render(payload({ pref_chat_id: '' }))
    expect(w.get('.hl-notice').text()).toContain('TG_CHAT_ID')
    const subs = w.findAll('.builtin-card button').filter((b) => b.text() === '订阅')
    expect(subs).toHaveLength(6)
    expect(subs.every((b) => b.attributes('disabled') !== undefined)).toBe(true)
  })

  it('页首说明订阅会复制默认规则、只追之后新上榜的，现有条目要处理就去补抓', async () => {
    const w = await render(payload({ default_rules: { min_rating: 7.5, auto_top_n: 10 } }))
    const lede = w.get('.bp-lede')
    expect(lede.text()).toContain('只追订阅之后新上榜、符合规则的条目')
    expect(lede.text()).toContain('补抓')
    expect(lede.text()).not.toContain('现有条目也会建订阅')
    expect(lede.text()).toContain('7.5')
    expect(lede.findAllComponents(RouterLinkStub).map((l: VueWrapper) => (l.props() as { to: unknown }).to)).toContain('/admin/hotlist/defaults')
  })

  it('没有默认规则时说明不做筛选', async () => {
    const w = await render(payload({ default_rules: {} }))
    expect(w.get('.bp-lede').text()).toContain('还没有默认规则，订阅后不做筛选：之后新上榜的条目都会建订阅')
  })

  it('后端说这个会话已经订阅过（列表还没刷新）：如实提示原有进度和规则都保留，并刷新', async () => {
    const w = await render()
    api.addSubscription.mockResolvedValueOnce({ already_subscribed: true, list_key: 'movie_real_time_hotest' })
    await btn(w, 'movie_real_time_hotest', '订阅')!.trigger('click')
    await flushPromises()
    expect(toast.info).toHaveBeenCalledWith(expect.stringContaining('原有进度和规则都保留'), { duration: 6000 })
    expect(toast.success).not.toHaveBeenCalled()
    expect(api.fetchList).toHaveBeenCalledTimes(2)
  })

  it('订阅请求超时不当失败：提示稍后刷新看看、先别重复点，并刷新', async () => {
    const w = await render()
    api.addSubscription.mockRejectedValueOnce(new TimeoutError())
    await btn(w, 'movie_real_time_hotest', '订阅')!.trigger('click')
    await flushPromises()
    expect(toast.warn).toHaveBeenCalledWith(expect.stringContaining('先别重复'), { duration: 6000 })
    expect(toast.error).not.toHaveBeenCalled()
    expect(api.fetchList).toHaveBeenCalledTimes(2)
  })

  it('链接订阅带上当前前 N 名：提示附上处理结果，关掉弹窗并刷新', async () => {
    const w = await render()
    api.addSubscription.mockResolvedValueOnce({ already_subscribed: false, list_key: 'movie_showing', include_current: { start: 0, fetched: 10, created_ok: 3, created_fail: 0, skipped: 7 } })
    await w.findAll('button').find((b) => b.text() === '链接订阅')!.trigger('click')
    const modal = w.getComponent({ name: 'AddSubModal' })
    modal.vm.$emit('submit', { chat_id: 123, url: 'https://m.douban.com/subject_collection/movie_showing/', include_current: 10 })
    await flushPromises()
    expect(api.addSubscription).toHaveBeenCalledWith({ chat_id: 123, url: 'https://m.douban.com/subject_collection/movie_showing/', include_current: 10 })
    expect(toast.success).toHaveBeenCalledWith('添加成功 · 第 1–10 名：订阅成功 3 个，不符合规则 7 个', { duration: 6000 })
    expect(modal.props('open')).toBe(false)
    expect(api.fetchList).toHaveBeenCalledTimes(2)
  })

  it('榜单检查关闭时页首不说「下次检查」，由页面提示说明', async () => {
    const w = await render(payload({ hotlist_enabled: false }))
    expect(w.get('.hl-notice').text()).toContain('HOTLIST_ENABLED')
    expect(w.get('.bp-lede').text()).not.toContain('下次检查')
  })

  it('页头「链接订阅」打开添加弹窗', async () => {
    const w = await render()
    const modal = w.getComponent({ name: 'AddSubModal' })
    expect(modal.props('open')).toBe(false)
    await w.findAll('button').find((b) => b.text() === '链接订阅')!.trigger('click')
    expect(modal.props('open')).toBe(true)
  })
})
