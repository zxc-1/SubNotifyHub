// 新订阅默认规则页：页首说明作用范围、三组规则全部展开、规则预览、未保存浮条（放弃 / 保存）、「应用到已有订阅…」。
// 只 mock 网络（API）、toast、页头外壳、添加弹窗与应用抽屉（抽屉有自己的测试）；store 与规则表单用真实实现。
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { enableAutoUnmount, flushPromises, mount, RouterLinkStub, type VueWrapper } from '@vue/test-utils'
import { reactive } from 'vue'
import type { HotlistListPayload, Subscription } from '@/features/hotlist/api'
import { useHotlistStore } from '@/features/hotlist/store'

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

vi.mock('@/features/hotlist/api', () => ({ useHotlistApi: () => api }))
vi.mock('@/composables/useToast', () => ({ useToast: () => toast }))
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
vi.mock('@/features/hotlist/components/ApplyDefaultsDrawer.vue', () => ({
  default: { name: 'ApplyDefaultsDrawer', props: ['open', 'subs', 'defaults', 'titleOf', 'run', 'prefChatId'], emits: ['close', 'done'], template: '<div />' },
}))

const DefaultsPage = (await import('@/features/hotlist/DefaultsPage.vue')).default

const S = (list_key: string, auto_rules: Record<string, unknown>): Subscription => ({ chat_id: 123, list_key, filters: { auto_rules } })

function payload(extra: Partial<HotlistListPayload> = {}): HotlistListPayload {
  return {
    builtins: [
      { key: 'movie_weekly_best', title: '一周口碑电影榜' },
      { key: 'tv_hot', title: '热门剧集' },
    ],
    // 一周口碑电影榜与默认规则不同；热门剧集一致
    subscriptions: [S('movie_weekly_best', { min_rating: 7, tag_white: ['动画'] }), S('tv_hot', { min_rating: 7.5 })],
    snapshots: {},
    ignores: {},
    pref_chat_id: 123,
    default_rules: { min_rating: 7.5 },
    ...extra,
  }
}

async function render(data: HotlistListPayload = payload()): Promise<VueWrapper> {
  api.fetchList.mockResolvedValue(data)
  const w = mount(DefaultsPage, { global: { stubs: { RouterLink: RouterLinkStub } }, attachTo: document.body })
  await flushPromises()
  return w
}
const dock = (w: VueWrapper) => w.get('#hlDirtyDock')
const applyBtn = (w: VueWrapper) => w.get('[data-action="apply-defaults"]')
async function pick(w: VueWrapper, id: string, value: string): Promise<void> {
  const sel = w.get(`#${id}`)
  ;(sel.element as HTMLSelectElement).value = value
  await sel.trigger('change')
}

enableAutoUnmount(afterEach)

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
})

describe('新订阅默认规则页', () => {
  it('批量抽屉按打开时的规则与订阅版本预览，列表刷新后仍用原快照写回', async () => {
    const sub = { ...S('movie_weekly_best', { min_rating: 7 }), rules_version: 0, generation: 'opened' }
    const w = await render(payload({ subscriptions: [sub] }))
    await applyBtn(w).trigger('click')
    const drawer = w.getComponent({ name: 'ApplyDefaultsDrawer' })
    api.fetchList.mockResolvedValue(payload({ subscriptions: [{ ...sub, rules_version: 4, generation: 'recreated' }], default_rules: { min_rating: 9 } }))
    await useHotlistStore().loadList()
    await flushPromises()
    expect(drawer.props('subs')[0]).toEqual(sub)
    expect(drawer.props('defaults')).toEqual({ min_rating: 7.5 })
    api.patchSubscription.mockRejectedValueOnce(new Error('冲突'))
    await drawer.props('run')(drawer.props('subs'), vi.fn())
    expect(api.patchSubscription).toHaveBeenCalledWith(123, 'movie_weekly_best', { auto_rules: { min_rating: 7.5 }, top_n: null }, { expected_version: 0, expected_generation: 'opened' })
  })

  it('无效年份草稿禁止保存，保留输入并显示原因', async () => {
    const w = await render()
    await pick(w, 'dfYearMin', '2024')
    await pick(w, 'dfYearMax', '2020')
    expect(w.get('[data-action="save-defaults"]').attributes('disabled')).toBeDefined()
    expect(w.text()).toContain('起始年份不能晚于结束年份')
    expect(api.saveDefaultRules).not.toHaveBeenCalled()
    expect((w.get('#dfYearMin').element as HTMLSelectElement).value).toBe('2024')
  })

  it('页首写明作用范围；三组规则全部展开；规则预览汇总已保存的规则；没有改动时浮条收起', async () => {
    const w = await render()
    const lede = w.get('.dp-lede').text()
    expect(lede).toContain('「订阅榜单」和「链接订阅」新建订阅时复制一份')
    expect(lede).toContain('已有订阅不受影响')
    expect(lede).toContain('Telegram 里建的订阅不用这里的规则')
    expect(w.findAll('h2.rf-title').map((h) => h.text())).toEqual(['质量门槛', '范围', '标题关键词'])
    expect((w.get('#dfMinRating').element as HTMLSelectElement).value).toBe('7.5')
    const preview = w.get('.dp-preview')
    expect(preview.text()).toContain('评分≥ 7.5')
    expect(preview.find('.dp-draft').exists()).toBe(false)
    expect(dock(w).classes()).not.toContain('is-visible')
    expect(dock(w).attributes('aria-hidden')).toBe('true')
  })

  it('改一项：浮条出现并计数，预览跟着草稿走、标「未保存」；放弃后回到已保存的值', async () => {
    const w = await render()
    await pick(w, 'dfMinRating', '8')
    expect(dock(w).classes()).toContain('is-visible')
    expect(dock(w).attributes('aria-hidden')).toBeUndefined()
    expect(w.get('#hlDirtyCount').text()).toBe('1')
    expect(w.get('.dp-preview').text()).toContain('评分≥ 8')
    expect(w.find('.dp-draft').exists()).toBe(true)

    await w.get('[data-action="discard-defaults"]').trigger('click')
    expect(dock(w).classes()).not.toContain('is-visible')
    expect((w.get('#dfMinRating').element as HTMLSelectElement).value).toBe('7.5')
    expect(toast.info).toHaveBeenCalledWith('已放弃未保存的变更')
  })

  it('保存：发出规范化后的规则，成功后提示、浮条收起、预览更新', async () => {
    const w = await render()
    api.saveDefaultRules.mockImplementation(async (rules: Record<string, unknown>) => ({ rules }))
    await pick(w, 'dfMinRating', '8')
    const kw = w.get('#dfKwWhite')
    await kw.setValue('科幻')
    await kw.trigger('keydown', { key: 'Enter' })
    expect(w.get('#hlDirtyCount').text()).toBe('2')

    await w.get('[data-action="save-defaults"]').trigger('click')
    await flushPromises()
    expect(api.saveDefaultRules).toHaveBeenCalledWith({ min_rating: 8, kw_white: ['科幻'] })
    expect(toast.success).toHaveBeenCalledWith('默认规则已保存')
    expect(dock(w).classes()).not.toContain('is-visible')
    expect(w.find('.dp-draft').exists()).toBe(false)
    expect(w.get('.dp-preview').text()).toContain('标题含科幻')
  })

  it('保存失败：提示原因，草稿和浮条都留着', async () => {
    const w = await render()
    api.saveDefaultRules.mockRejectedValueOnce(new Error('磁盘只读'))
    await pick(w, 'dfMinRating', '8')
    await w.get('[data-action="save-defaults"]').trigger('click')
    await flushPromises()
    expect(toast.error).toHaveBeenCalledWith('保存失败：磁盘只读')
    expect(dock(w).classes()).toContain('is-visible')
    expect((w.get('#dfMinRating').element as HTMLSelectElement).value).toBe('8')
  })

  it('「应用到已有订阅…」用已保存的规则：有未保存改动时先要保存；打开抽屉传入全部订阅', async () => {
    const w = await render()
    expect(w.get('.dp-apply-hint').text()).toContain('1 个订阅与默认规则不同')
    await pick(w, 'dfMinRating', '8')
    expect(applyBtn(w).attributes('disabled')).toBeDefined()
    expect(w.get('.dp-apply-hint').text()).toContain('先保存')
    await w.get('[data-action="discard-defaults"]').trigger('click')

    expect(applyBtn(w).attributes('disabled')).toBeUndefined()
    await applyBtn(w).trigger('click')
    const drawer = w.getComponent({ name: 'ApplyDefaultsDrawer' })
    expect(drawer.props('open')).toBe(true)
    expect(drawer.props('defaults')).toEqual({ min_rating: 7.5 })
    expect(drawer.props('subs').map((s: Subscription) => s.list_key)).toEqual(['movie_weekly_best', 'tv_hot'])
    expect(drawer.props('titleOf')(drawer.props('subs')[0])).toBe('一周口碑电影榜')
    expect(drawer.props('prefChatId')).toBe(123)
  })

  it('抽屉逐个写回时只改表单管的字段；全部成功提示并关闭，有失败时提示数量、抽屉留着', async () => {
    const w = await render()
    await applyBtn(w).trigger('click')
    const drawer = w.getComponent({ name: 'ApplyDefaultsDrawer' })
    api.patchSubscription.mockResolvedValue({})
    const progress = vi.fn()
    const r = await drawer.props('run')([drawer.props('subs')[0]], progress)
    expect(api.patchSubscription).toHaveBeenCalledWith(123, 'movie_weekly_best', { auto_rules: { tag_white: ['动画'], min_rating: 7.5 }, top_n: null })
    expect(progress).toHaveBeenCalledWith(1, 1)
    expect(r).toEqual({ applied: 1, failed: [] })

    drawer.vm.$emit('done', { applied: 1, failed: 2 })
    await flushPromises()
    expect(toast.warn).toHaveBeenCalledWith('已应用到 1 个订阅，2 个没有写入，原因见抽屉里的列表')
    expect(drawer.props('open')).toBe(true)

    drawer.vm.$emit('done', { applied: 3, failed: 0 })
    await flushPromises()
    expect(toast.success).toHaveBeenCalledWith('已应用到 3 个订阅')
    expect(drawer.props('open')).toBe(false)
  })

  it('没有订阅时不能应用，并说明新建的订阅会自动复制', async () => {
    const w = await render(payload({ subscriptions: [] }))
    expect(applyBtn(w).attributes('disabled')).toBeDefined()
    expect(w.get('.dp-apply-hint').text()).toContain('还没有订阅')
  })

  it('已有订阅都和默认规则一致时照样能打开抽屉核对', async () => {
    const w = await render(payload({ subscriptions: [S('tv_hot', { min_rating: 7.5 })] }))
    expect(w.get('.dp-apply-hint').text()).toContain('现有订阅都和默认规则一致')
    expect(applyBtn(w).attributes('disabled')).toBeUndefined()
  })
})
