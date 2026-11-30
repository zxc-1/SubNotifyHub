// 我的订阅页：货架列表、状态快速筛选与计数、搜索、类型、补抓确认与结果、删除、全局开关提示、分页、视图切换。
// 只 mock 网络（API）、toast / confirm、页头外壳与抽屉；store、货架、更多菜单用真实实现。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { enableAutoUnmount, flushPromises, mount, RouterLinkStub, type VueWrapper } from '@vue/test-utils'
import { reactive } from 'vue'
import { ApiError, TimeoutError } from '@/api/errors'
import FilterChip from '@/components/FilterChip.vue'
import type { HotlistListPayload, Subscription } from '@/features/hotlist/api'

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
vi.mock('@/features/hotlist/components/AddSubModal.vue', () => ({ default: { template: '<div />' } }))
vi.mock('@/features/hotlist/components/ItemsDrawer.vue', () => ({
  default: { name: 'ItemsDrawer', props: ['open', 'title', 'listKey', 'snapshot'], template: '<div />' },
}))
vi.mock('@/features/hotlist/components/EditRulesDrawer.vue', () => ({
  default: { name: 'EditRulesDrawer', props: ['open', 'sub', 'title', 'prefChatId', 'saving', 'saveError', 'conflict', 'deleted'], emits: ['close', 'save', 'reload'], template: '<div />' },
}))

const MySubsPage = (await import('@/features/hotlist/MySubsPage.vue')).default

const now = Date.now() / 1000
const S = (list_key: string, filters: Subscription['filters'] = {}, chat_id = 123): Subscription => ({ chat_id, list_key, filters })

function payload(extra: Partial<HotlistListPayload> = {}): HotlistListPayload {
  return {
    builtins: [
      { key: 'movie_weekly_best', title: '一周口碑电影榜' },
      { key: 'movie_top250', title: '豆瓣电影 Top250' },
      { key: 'tv_hot', title: '热门剧集' },
    ],
    subscriptions: [S('movie_weekly_best', { auto_rules: { min_rating: 7 } }), S('movie_top250', { backfill_cursor: 40 }), S('tv_hot')],
    snapshots: {
      movie_weekly_best: {
        list_key: 'movie_weekly_best',
        last_success_ts: now - 240,
        last_items: [{ title: '好东西', rating: 9.1, rank: 1 }],
      },
      movie_top250: {
        list_key: 'movie_top250',
        last_success_ts: now - 172800,
        last_error_ts: now - 1500,
        last_error_reason: 'fetch_exception',
        last_error_detail: 'HTTP 403',
        last_items: [{ title: '肖申克的救赎', rating: 9.7, rank: 1 }],
      },
    },
    ignores: {},
    pref_chat_id: 123,
    default_rules: {},
    ...extra,
  }
}

async function render(data: HotlistListPayload = payload()): Promise<VueWrapper> {
  api.fetchList.mockResolvedValue(data)
  const w = mount(MySubsPage, { global: { stubs: { RouterLink: RouterLinkStub } } })
  await flushPromises()
  return w
}
const keys = (w: VueWrapper) => w.findAll('.hl-shelf').map((s) => s.attributes('data-key'))
const qf = (w: VueWrapper, text: string) => w.findAll('.m-qf').find((b) => b.text().startsWith(text))!
const qfCount = (w: VueWrapper, text: string) => qf(w, text).find('.m-qf-n').text()
const shelf = (w: VueWrapper, key: string) => w.get(`.hl-shelf[data-key="${key}"]`)

enableAutoUnmount(afterEach)

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  localStorage.clear()
})

describe('我的订阅页', () => {
  it('冲突后重新加载遇到降级空列表时保留草稿和重新加载入口，不误报已删除', async () => {
    const w = await render()
    await shelf(w, 'movie_weekly_best').get('button[aria-label="编辑规则"]').trigger('click')
    const edit = w.getComponent({ name: 'EditRulesDrawer' })
    api.patchSubscription.mockRejectedValueOnce(new ApiError('冲突', 409))
    edit.vm.$emit('save', { auto_rules: { min_rating: 9 }, top_n: null })
    await flushPromises()
    api.fetchList.mockResolvedValueOnce(payload({ degraded: true, detail: '存储暂不可用', subscriptions: [] }))
    confirm.mockResolvedValueOnce(true)
    edit.vm.$emit('reload')
    await flushPromises()
    expect(edit.props('open')).toBe(true)
    expect(edit.props('conflict')).toBe(true)
    expect(edit.props('deleted')).toBe(false)
    expect(edit.props('saveError')).toContain('存储暂不可用')
    expect(edit.props('saveError')).toContain('草稿已保留')
    expect(edit.props('saveError')).not.toContain('已被删除')
  })

  it('415等其他保存错误保留输入并显示原始原因，不冒充版本冲突', async () => {
    const w = await render()
    await shelf(w, 'movie_weekly_best').get('button[aria-label="编辑规则"]').trigger('click')
    const edit = w.getComponent({ name: 'EditRulesDrawer' })
    api.patchSubscription.mockRejectedValueOnce(new ApiError('不支持此请求类型', 415))
    edit.vm.$emit('save', { auto_rules: { min_rating: 9 }, top_n: null })
    await flushPromises()
    expect(edit.props('open')).toBe(true)
    expect(edit.props('conflict')).toBe(false)
    expect(edit.props('deleted')).toBe(false)
    expect(edit.props('saveError')).toBe('不支持此请求类型')
  })

  it('规则冲突保留抽屉，不自动重发；重新加载必须先确认放弃草稿，404明确说明已删除', async () => {
    const sub = { ...S('movie_weekly_best'), rules_version: 0, generation: 'old' }
    const w = await render(payload({ subscriptions: [sub] }))
    await shelf(w, sub.list_key).get('button[aria-label="编辑规则"]').trigger('click')
    const edit = w.getComponent({ name: 'EditRulesDrawer' })
    api.patchSubscription.mockRejectedValueOnce(new ApiError('版本冲突', 409))
    const patch = { auto_rules: { min_rating: 9 }, top_n: null }
    const expected = { expected_version: 0, expected_generation: 'old' }
    edit.vm.$emit('save', patch, expected)
    await flushPromises()
    expect(api.patchSubscription).toHaveBeenCalledWith(123, sub.list_key, patch, expected)
    expect(edit.props('open')).toBe(true)
    expect(edit.props('conflict')).toBe(true)
    expect(edit.props('saveError')).toContain('草稿已保留')
    expect(api.fetchList).toHaveBeenCalledTimes(1)
    confirm.mockResolvedValueOnce(false)
    edit.vm.$emit('reload')
    await flushPromises()
    expect(confirm.mock.calls.at(-1)![0].message).toContain('放弃')
    expect(api.fetchList).toHaveBeenCalledTimes(1)
    confirm.mockResolvedValueOnce(true)
    edit.vm.$emit('reload')
    await flushPromises()
    expect(api.fetchList).toHaveBeenCalledTimes(2)
    expect(edit.props('conflict')).toBe(false)
    api.patchSubscription.mockRejectedValueOnce(new ApiError('not found', 404))
    edit.vm.$emit('save', patch, expected)
    await flushPromises()
    expect(edit.props('open')).toBe(true)
    expect(edit.props('deleted')).toBe(true)
    expect(edit.props('saveError')).toContain('已被删除')
  })

  it('冲突后重新加载失败保留冲突和草稿入口，不自动关闭抽屉', async () => {
    const w = await render()
    await shelf(w, 'movie_weekly_best').get('button[aria-label="编辑规则"]').trigger('click')
    const edit = w.getComponent({ name: 'EditRulesDrawer' })
    api.patchSubscription.mockRejectedValueOnce(new ApiError('冲突', 409))
    edit.vm.$emit('save', { auto_rules: { min_rating: 9 }, top_n: null })
    await flushPromises()
    api.fetchList.mockRejectedValueOnce(new Error('网络异常'))
    confirm.mockResolvedValueOnce(true)
    edit.vm.$emit('reload')
    await flushPromises()
    expect(edit.props('open')).toBe(true)
    expect(edit.props('conflict')).toBe(true)
    expect(edit.props('saveError')).toContain('草稿已保留')
    expect(edit.props('saveError')).toContain('网络异常')
    expect(api.patchSubscription).toHaveBeenCalledTimes(1)
  })

  it('确认暂停期间列表刷新仍使用点击时的版本和 generation', async () => {
    const sub = { ...S('movie_weekly_best'), rules_version: 0, generation: 'clicked' }
    const w = await render(payload({ subscriptions: [sub] }))
    confirm.mockResolvedValueOnce(true)
    api.patchSubscription.mockResolvedValue({})
    const s = shelf(w, sub.list_key)
    await s.get('button[aria-haspopup="menu"]').trigger('click')
    await s.findAll('[role="menuitem"]').find(b => b.text() === '暂停订阅')!.trigger('click')
    await flushPromises()
    expect(api.patchSubscription).toHaveBeenCalledWith(123, sub.list_key, { notify_new_items: false }, { expected_version: 0, expected_generation: 'clicked' })
  })

  it('货架分别显示抓取与订阅成功时间，以及缺失资料和最早重试资格', async () => {
    const sub = { ...S('movie_weekly_best'), status: { fetched: 3, rule_rejected: 1, metadata_pending: 1, pending_count: 1, created_ok: 1, created_fail: 0, already_subscribed: 0, reason: 'missing:year', last_subscription_success: now - 60, next_retry_ts: now + 600 } }
    const w = await render(payload({ subscriptions: [sub] }))
    const s = shelf(w, sub.list_key)
    expect(s.text()).toContain('待补资料 1 个')
    expect(s.text()).toContain('年份')
    expect(s.text()).toContain('最早')
    expect(s.text()).toContain('后续轮询')
    expect(s.text()).toContain('订阅成功于')
    expect(s.text()).toContain('榜单抓取于')
    expect(s.text()).not.toContain('missing:year')
    expect(s.text()).not.toContain('确认无资料')
  })

  it('每个订阅一条货架；状态按钮带计数，有失败时失败数标红；页首按真实轮询间隔说明', async () => {
    const w = await render(payload({ poll_interval_sec: 1800 }))
    expect(keys(w)).toEqual(['movie_weekly_best', 'movie_top250', 'tv_hot'])
    expect(shelf(w, 'movie_top250').attributes('data-state')).toBe('error')
    expect(shelf(w, 'tv_hot').attributes('data-state')).toBe('pending')
    expect(qfCount(w, '全部')).toBe('3')
    expect(qfCount(w, '抓取正常')).toBe('1')
    expect(qfCount(w, '抓取失败')).toBe('1')
    expect(qfCount(w, '等待首次抓取')).toBe('1')
    expect(qf(w, '抓取失败').classes()).toContain('tone-err')
    expect(qf(w, '全部').attributes('aria-pressed')).toBe('true')
    expect(w.text()).toContain('约每 30 分钟')
  })

  it('点状态按钮只看这一类，计数不随之变化；再点「全部」恢复', async () => {
    const w = await render()
    await qf(w, '抓取失败').trigger('click')
    expect(keys(w)).toEqual(['movie_top250'])
    expect(qf(w, '抓取失败').attributes('aria-pressed')).toBe('true')
    expect(qfCount(w, '全部')).toBe('3')
    expect(qfCount(w, '抓取正常')).toBe('1')
    expect(shelf(w, 'movie_top250').text()).toContain('最近一次抓取失败')
    await qf(w, '等待首次抓取').trigger('click')
    expect(keys(w)).toEqual(['tv_hot'])
    await qf(w, '全部').trigger('click')
    expect(keys(w)).toHaveLength(3)
  })

  it('搜索按标题或榜单 Key 过滤并重算计数；没有结果时可一键清空筛选', async () => {
    const w = await render()
    const input = w.get('input[type="search"]')
    await input.setValue('口碑')
    await input.trigger('change')
    expect(keys(w)).toEqual(['movie_weekly_best'])
    expect(qfCount(w, '全部')).toBe('1')
    expect(qfCount(w, '抓取失败')).toBe('0')
    expect(qf(w, '抓取失败').classes()).not.toContain('tone-err')

    await input.setValue('tv_hot')
    await input.trigger('change')
    expect(keys(w)).toEqual(['tv_hot'])

    await input.setValue('不存在的榜单')
    await input.trigger('change')
    expect(keys(w)).toEqual([])
    expect(w.text()).toContain('没有匹配的订阅')
    await w.findAll('button').find((b) => b.text() === '清空筛选')!.trigger('click')
    expect(keys(w)).toHaveLength(3)
    expect((input.element as HTMLInputElement).value).toBe('')
  })

  it('订阅里有两种以上类型才出现类型筛选，选项只列现有类型', async () => {
    const w = await render()
    const chip = w.getComponent(FilterChip)
    expect(chip.props('options').map((o: { value: string }) => o.value)).toEqual(['', 'movie', 'tv'])
    chip.vm.$emit('update:modelValue', 'tv')
    await flushPromises()
    expect(keys(w)).toEqual(['tv_hot'])
    expect(qfCount(w, '全部')).toBe('1')
  })

  it('只有一种类型时不显示类型筛选', async () => {
    const w = await render(payload({ subscriptions: [S('movie_weekly_best'), S('movie_top250')] }))
    expect(w.findComponent(FilterChip).exists()).toBe(false)
  })

  it('补抓先确认名次范围；进行中这一条置灰，完成后按结果提示并刷新列表', async () => {
    const w = await render()
    confirm.mockResolvedValue(true)
    let release!: (v: unknown) => void
    api.backfillNext.mockReturnValue(new Promise((r) => (release = r)))

    await shelf(w, 'movie_top250').get('.hl-backfill').trigger('click')
    await flushPromises()
    const ask = confirm.mock.calls[0][0]
    expect(ask.title).toContain('第 41–60 名')
    expect(ask.message).toContain('Telegram')
    expect(api.backfillNext).toHaveBeenCalledWith(123, 'movie_top250')
    const btn = shelf(w, 'movie_top250').get('.hl-backfill')
    expect(btn.text()).toContain('补抓中')
    expect(btn.attributes('disabled')).toBeDefined()
    expect(shelf(w, 'movie_weekly_best').get('.hl-backfill').attributes('disabled')).toBeUndefined()

    release({ start: 40, page_size: 20, fetched: 20, created_ok: 3, created_fail: 0, skipped: 17, next_cursor: 60 })
    await flushPromises()
    expect(toast.success).toHaveBeenCalledWith('豆瓣电影 Top250 · 第 41–60 名：订阅成功 3 个，不符合规则 17 个')
    expect(api.fetchList).toHaveBeenCalledTimes(2)
    expect(shelf(w, 'movie_top250').get('.hl-backfill').attributes('disabled')).toBeUndefined()
  })

  it('补抓取消不发请求；超时提示后端可能仍在处理并刷新；失败直接报原因', async () => {
    const w = await render()
    const click = () => shelf(w, 'movie_top250').get('.hl-backfill').trigger('click')

    confirm.mockResolvedValueOnce(false)
    await click()
    await flushPromises()
    expect(api.backfillNext).not.toHaveBeenCalled()

    confirm.mockResolvedValue(true)
    api.backfillNext.mockRejectedValueOnce(new TimeoutError())
    await click()
    await flushPromises()
    expect(toast.warn).toHaveBeenCalledWith(expect.stringContaining('后端可能还在处理'))
    expect(api.fetchList).toHaveBeenCalledTimes(2)

    api.backfillNext.mockRejectedValueOnce(new Error('全局已关闭自动建订阅'))
    await click()
    await flushPromises()
    expect(toast.error).toHaveBeenCalledWith('补抓失败：全局已关闭自动建订阅')
    expect(api.fetchList).toHaveBeenCalledTimes(2)
  })

  it('删除在「更多」菜单里；同一榜单订到两个会话时只删点的那一条', async () => {
    const w = await render(payload({ subscriptions: [S('movie_top250', {}, 123), S('movie_top250', {}, -1002901)] }))
    confirm.mockResolvedValue(true)
    api.deleteSubscription.mockResolvedValue({})
    const second = w.findAll('.hl-shelf')[1]
    await second.get('button[aria-haspopup="menu"]').trigger('click')
    await second.get('[role="menuitem"][aria-label="删除订阅"]').trigger('click')
    await flushPromises()
    expect(confirm).toHaveBeenCalledWith(expect.objectContaining({ title: '删除订阅', okText: '删除', danger: true }))
    expect(confirm.mock.calls[0][0].message).toContain('豆瓣电影 Top250')
    expect(confirm.mock.calls[0][0].message).toContain('群组 ···2901')
    expect(api.deleteSubscription).toHaveBeenCalledWith(-1002901, 'movie_top250')
    expect(toast.success).toHaveBeenCalledWith('已删除')
    expect(api.fetchList).toHaveBeenCalledTimes(2)
  })

  it('暂停的订阅标「已暂停」并说明不会自动建订阅，一键恢复后写回并刷新', async () => {
    const paused = { ...S('movie_top250', { notify_new_items: false }), paused: true }
    const w = await render(payload({ subscriptions: [paused, S('tv_hot')] }))
    api.patchSubscription.mockResolvedValue({})
    const s = shelf(w, 'movie_top250')
    expect(s.attributes('data-paused')).toBe('true')
    expect(s.get('.hl-paused-status').text()).toBe('已暂停')
    expect(s.get('.hl-shelf-paused').text()).toContain('暂停期间上榜的不会自动建订阅')
    expect(shelf(w, 'tv_hot').find('.hl-shelf-paused').exists()).toBe(false)

    await s.get('.hl-shelf-paused button').trigger('click')
    await flushPromises()

    expect(api.patchSubscription).toHaveBeenCalledWith(123, 'movie_top250', { notify_new_items: true })
    expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('已恢复'))
    expect(api.fetchList).toHaveBeenCalledTimes(2)
  })

  it('恢复时后端报告暂停期间漏掉的条目：提示补抓（长提示），不是只说「已恢复」', async () => {
    const paused = { ...S('movie_top250', { notify_new_items: false }), paused: true }
    const w = await render(payload({ subscriptions: [paused] }))
    api.patchSubscription.mockResolvedValue({ ok: true, backfill_reset: true, paused_pending: 3 })

    await shelf(w, 'movie_top250').get('.hl-shelf-paused button').trigger('click')
    await flushPromises()

    const [text, opts] = toast.success.mock.calls.at(-1)!
    expect(text).toContain('暂停期间上榜的 3 个还没建订阅')
    expect(text).toContain('从第 1 名起')
    expect(opts).toEqual({ duration: 6000 })
  })

  it('「更多」菜单里可以暂停：先确认说明后果，再写回并刷新；暂停的订阅菜单里换成「恢复」', async () => {
    const w = await render(payload({ subscriptions: [S('tv_hot'), { ...S('movie_top250', { notify_new_items: false }), paused: true }] }))
    confirm.mockResolvedValue(true)
    api.patchSubscription.mockResolvedValue({})
    const s = shelf(w, 'tv_hot')
    await s.get('button[aria-haspopup="menu"]').trigger('click')
    await s.findAll('[role="menuitem"]').find((b) => b.text() === '暂停订阅')!.trigger('click')
    await flushPromises()

    expect(confirm.mock.calls[0][0].message).toContain('恢复后从当时的榜单接着追')
    expect(api.patchSubscription).toHaveBeenCalledWith(123, 'tv_hot', { notify_new_items: false })
    expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('已暂停'))

    const p = shelf(w, 'movie_top250')
    await p.get('button[aria-haspopup="menu"]').trigger('click')
    const labels = p.findAll('[role="menuitem"]').map((b) => b.text())
    expect(labels).toContain('恢复订阅')
    expect(labels).not.toContain('暂停订阅')
  })

  it('暂停取消不发请求；写回失败直接报原因', async () => {
    const w = await render(payload({ subscriptions: [S('tv_hot')] }))
    const s = shelf(w, 'tv_hot')
    confirm.mockResolvedValue(false)
    await s.get('button[aria-haspopup="menu"]').trigger('click')
    await s.findAll('[role="menuitem"]').find((b) => b.text() === '暂停订阅')!.trigger('click')
    await flushPromises()
    expect(api.patchSubscription).not.toHaveBeenCalled()

    confirm.mockResolvedValue(true)
    api.patchSubscription.mockRejectedValue(new Error('数据库忙'))
    await s.get('button[aria-haspopup="menu"]').trigger('click')
    await s.findAll('[role="menuitem"]').find((b) => b.text() === '暂停订阅')!.trigger('click')
    await flushPromises()
    expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('数据库忙'))
  })

  it('编辑规则抽屉只写回点的那一条并刷新；「查看全部条目」打开条目抽屉', async () => {
    const w = await render()
    api.patchSubscription.mockResolvedValue({})
    await shelf(w, 'movie_weekly_best').get('button[aria-label="编辑规则"]').trigger('click')
    const edit = w.getComponent({ name: 'EditRulesDrawer' })
    expect(edit.props('open')).toBe(true)
    expect(edit.props('sub')).toMatchObject({ chat_id: 123, list_key: 'movie_weekly_best' })
    expect(edit.props('title')).toBe('一周口碑电影榜')
    const patch = { auto_rules: { min_rating: 8 }, top_n: null }
    edit.vm.$emit('save', patch)
    await flushPromises()
    expect(api.patchSubscription).toHaveBeenCalledWith(123, 'movie_weekly_best', patch)
    expect(toast.success).toHaveBeenCalledWith('规则已保存')
    expect(edit.props('open')).toBe(false)
    expect(api.fetchList).toHaveBeenCalledTimes(2)

    const s = shelf(w, 'movie_weekly_best')
    await s.get('button[aria-haspopup="menu"]').trigger('click')
    await s.findAll('[role="menuitem"]').find((b) => b.text() === '查看全部条目')!.trigger('click')
    const items = w.getComponent({ name: 'ItemsDrawer' })
    expect(items.props('open')).toBe(true)
    expect(items.props('title')).toBe('一周口碑电影榜')
    expect(items.props('listKey')).toBe('movie_weekly_best')
  })

  it('榜单检查关闭时页首提示、不再写「约每小时」，货架也不说会自动重试', async () => {
    const w = await render(payload({ hotlist_enabled: false }))
    expect(w.get('.hl-notice').text()).toContain('HOTLIST_ENABLED')
    expect(w.text()).not.toContain('约每小时')
    expect(shelf(w, 'tv_hot').text()).toContain('榜单检查已关闭')
    expect(shelf(w, 'movie_top250').text()).not.toContain('自动重试')
  })

  it('全局关闭自动建订阅时提示原因，补抓按钮置灰', async () => {
    const w = await render(payload({ auto_create_enabled: false }))
    expect(w.get('.hl-notice').text()).toContain('HOTLIST_AUTO_CREATE_SUBS')
    expect(shelf(w, 'movie_weekly_best').get('.hl-backfill').attributes('disabled')).toBeDefined()
  })

  it('超过 24 个订阅时分页', async () => {
    const many = Array.from({ length: 30 }, (_, i) => S(`movie_list_${i}`))
    const w = await render(payload({ subscriptions: many, snapshots: {} }))
    expect(keys(w)).toHaveLength(24)
    expect(w.get('.hl-pager').text()).toContain('1 / 2')
    await w.get('.hl-pager').findAll('button').find((b) => b.text() === '下一页')!.trigger('click')
    expect(keys(w)).toEqual(many.slice(24).map((s) => s.list_key))
    expect(w.get('.hl-pager').text()).toContain('2 / 2')
  })

  it('没有订阅时引导去发现榜单，不显示工具条', async () => {
    const w = await render(payload({ subscriptions: [], snapshots: {} }))
    const empty = w.get('#mysubsEmpty')
    expect(empty.text()).toContain('还没有订阅')
    expect(empty.findAllComponents(RouterLinkStub).map((l: VueWrapper) => (l.props() as { to: unknown }).to)).toContain('/admin/hotlist/builtins')
    expect(w.find('.m-toolbar').exists()).toBe(false)
  })

  it('海报 / 紧凑视图切换，选择记在本地', async () => {
    const w = await render()
    expect(w.findAll('.hl-shelf.is-compact')).toHaveLength(0)
    await w.findAll('button').find((b) => b.text() === '紧凑')!.trigger('click')
    expect(w.findAll('.hl-shelf.is-compact')).toHaveLength(3)

    setActivePinia(createPinia())
    const again = await render()
    expect(again.findAll('.hl-shelf.is-compact')).toHaveLength(3)
  })
})
