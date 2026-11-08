// 应用默认规则到已有订阅：先逐个列出会改什么，用户勾选后逐个写回。
// 只列与默认规则有差别的订阅；Telegram 设的类型标签不归默认规则管，原样保留。
// 写回失败的留在勾选里可以重试，其余已写好的不再勾选。

import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import type { AutoRules, Subscription } from '@/features/hotlist/api'

vi.mock('@/components/Drawer.vue', () => ({
  default: {
    props: ['open'],
    template: '<div v-if="open"><slot name="hero" title-id="t" /><slot /><slot name="footer" /></div>',
  },
}))

const { default: ApplyDefaultsDrawer } = await import('@/features/hotlist/components/ApplyDefaultsDrawer.vue')

const DEFAULTS: AutoRules = { min_rating: 7.5, kw_black: ['花絮'] }
const A: Subscription = { chat_id: 1, list_key: 'movie_weekly_best', filters: { auto_rules: { min_rating: 7, kw_black: ['花絮'] } } }
const B: Subscription = { chat_id: 1, list_key: 'tv_hot', filters: { auto_rules: { min_rating: 7.5, tag_white: ['动画'] } } }
const C: Subscription = { chat_id: 1, list_key: 'movie_top250', filters: { auto_rules: { min_rating: 7.5, kw_black: ['花絮'] } } }
const TITLES: Record<string, string> = { movie_weekly_best: '一周口碑电影榜', tv_hot: '热门剧集', movie_top250: '豆瓣电影 Top250' }

type RunResult = { applied: number; failed: Array<{ sub: Subscription; detail: string }> }
type Run = (targets: Subscription[], onProgress: (done: number, total: number) => void) => Promise<RunResult>

let wrapper: VueWrapper | null = null
function mountDrawer(opts: { subs?: Subscription[]; run?: Run } = {}) {
  const run = opts.run ?? vi.fn<Run>(async (targets) => ({ applied: targets.length, failed: [] }))
  wrapper = mount(ApplyDefaultsDrawer, {
    props: { open: true, subs: opts.subs ?? [A, B, C], defaults: DEFAULTS, titleOf: (s: Subscription) => TITLES[s.list_key], prefChatId: 1, run },
    attachTo: document.body,
  })
  return { w: wrapper, run }
}
const item = (w: VueWrapper, key: string) => w.find(`[data-key="${key}"]`)
const box = (w: VueWrapper, key: string) => item(w, key).find('input[type="checkbox"]').element as HTMLInputElement
const applyBtn = (w: VueWrapper) => w.findAll('button').find((b) => b.text().startsWith('应用'))!

afterEach(() => {
  wrapper?.unmount()
  wrapper = null
})

describe('ApplyDefaultsDrawer', () => {
  it('如实说明新规则管到哪些条目：订阅后新上榜的重新判断，订阅时就在榜上 / 补抓过 / 暂停期间上榜的要手动补抓', () => {
    const { w } = mountDrawer()
    const lede = w.get('.ad-lede').text()
    expect(lede).toContain('订阅后新上榜的会按新规则重新判断')
    expect(lede).toContain('暂停期间上榜的')
    expect(lede).toContain('手动补抓')
    expect(lede).toContain('已经建好的订阅不受影响')
  })

  it('只列与默认规则有差别的订阅，逐项写出会改什么；已一致的单独汇总；默认全选', () => {
    const { w } = mountDrawer()

    expect(item(w, 'movie_weekly_best').text()).toContain('一周口碑电影榜')
    expect(item(w, 'movie_weekly_best').text()).toContain('最低评分')
    expect(item(w, 'movie_weekly_best').text()).toContain('7.5')
    expect(item(w, 'movie_weekly_best').text()).not.toContain('标题不含')
    expect(item(w, 'tv_hot').text()).toContain('标题不含')
    expect(item(w, 'tv_hot').text()).toContain('花絮')
    expect(item(w, 'movie_top250').exists()).toBe(false)
    expect(w.find('.ad-same').text()).toContain('豆瓣电影 Top250')

    expect(box(w, 'movie_weekly_best').checked).toBe(true)
    expect(box(w, 'tv_hot').checked).toBe(true)
    expect(applyBtn(w).text()).toBe('应用到 2 个订阅')
  })

  it('不归默认规则管的规则标为保留', () => {
    const { w } = mountDrawer()

    expect(item(w, 'tv_hot').find('.ad-kept').text()).toContain('类型含')
    expect(item(w, 'tv_hot').find('.ad-kept').text()).toContain('动画')
    expect(item(w, 'movie_weekly_best').find('.ad-kept').exists()).toBe(false)
  })

  it('勾选决定应用哪些；部分勾选时全选框半选，点一下全选、再点一下全不选；一个都不选时不能应用', async () => {
    const { w } = mountDrawer()

    await item(w, 'tv_hot').find('input[type="checkbox"]').setValue(false)
    expect(applyBtn(w).text()).toBe('应用到 1 个订阅')

    const all = w.find('input[data-select-all]')
    const allEl = all.element as HTMLInputElement
    expect(allEl.indeterminate).toBe(true)
    // 半选框的 checked 是 false，浏览器里点一下变成勾选
    await all.setValue(true)
    expect(box(w, 'tv_hot').checked).toBe(true)
    expect(allEl.indeterminate).toBe(false)
    expect(applyBtn(w).text()).toBe('应用到 2 个订阅')

    await all.setValue(false)
    expect(box(w, 'movie_weekly_best').checked).toBe(false)
    expect(box(w, 'tv_hot').checked).toBe(false)
    expect(applyBtn(w).attributes('disabled')).toBeDefined()
  })

  it('应用时按列表顺序逐个写回勾选的订阅，显示进度；全部成功后通知页面', async () => {
    let release: () => void = () => {}
    const run = vi.fn<Run>(async (targets, onProgress) => {
      onProgress(1, targets.length)
      await new Promise<void>((r) => (release = r))
      onProgress(2, targets.length)
      return { applied: 2, failed: [] }
    })
    const { w } = mountDrawer({ run })

    await item(w, 'movie_weekly_best').find('input[type="checkbox"]').setValue(false)
    await item(w, 'movie_weekly_best').find('input[type="checkbox"]').setValue(true)
    await applyBtn(w).trigger('click')

    expect(run.mock.calls[0][0].map((s) => s.list_key)).toEqual(['movie_weekly_best', 'tv_hot'])
    expect(applyBtn(w).text()).toBe('应用中 1/2…')
    expect(applyBtn(w).attributes('disabled')).toBeDefined()
    expect(box(w, 'tv_hot').disabled).toBe(true)

    release()
    await vi.waitFor(() => expect(w.emitted('done')).toBeTruthy())
    expect(w.emitted('done')![0][0]).toEqual({ applied: 2, failed: 0 })
  })

  it('写回失败的逐个列出原因，留在勾选里可以重试；写好的不再勾选', async () => {
    const run = vi.fn<Run>(async () => ({ applied: 1, failed: [{ sub: B, detail: '订阅不存在' }] }))
    const { w } = mountDrawer({ run })

    await applyBtn(w).trigger('click')
    await vi.waitFor(() => expect(w.emitted('done')).toBeTruthy())

    expect(w.emitted('done')![0][0]).toEqual({ applied: 1, failed: 1 })
    const alert = w.find('[role="alert"]')
    expect(alert.text()).toContain('热门剧集')
    expect(alert.text()).toContain('订阅不存在')
    expect(box(w, 'tv_hot').checked).toBe(true)
    expect(box(w, 'movie_weekly_best').checked).toBe(false)
    expect(applyBtn(w).text()).toBe('应用到 1 个订阅')
  })

  it('全部已一致或还没有订阅时说明原因，不能应用', async () => {
    const { w } = mountDrawer({ subs: [C] })
    expect(w.text()).toContain('都已和默认规则一致')
    expect(applyBtn(w).attributes('disabled')).toBeDefined()
    w.unmount()

    const empty = mountDrawer({ subs: [] }).w
    expect(empty.text()).toContain('还没有订阅')
    expect(applyBtn(empty).attributes('disabled')).toBeDefined()
  })

  it('关掉再打开：重新全选，清掉上次的失败记录', async () => {
    const run = vi.fn<Run>(async () => ({ applied: 1, failed: [{ sub: B, detail: '订阅不存在' }] }))
    const { w } = mountDrawer({ run })
    await applyBtn(w).trigger('click')
    await vi.waitFor(() => expect(w.find('[role="alert"]').exists()).toBe(true))

    await w.setProps({ open: false })
    await w.setProps({ open: true })

    expect(w.find('[role="alert"]').exists()).toBe(false)
    expect(box(w, 'movie_weekly_best').checked).toBe(true)
    expect(box(w, 'tv_hot').checked).toBe(true)
  })
})
