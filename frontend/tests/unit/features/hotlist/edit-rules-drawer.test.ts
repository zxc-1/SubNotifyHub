// 编辑规则抽屉：只改表单管的字段，TG 端设的类型标签、旧的地区标记与暂停状态原样保留。
// 「只取前 N 名」改回「全部」时必须显式清掉旧的 top_n：
// 后端 patch 按键合并、值为 null 才删键（douban_hotlist/store_subscription_ops.py）；
// 不发 top_n 时旧值留在库里，还会作为 auto_top_n 的兜底继续截断（douban_hotlist/rules.py）。

import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import type { Subscription } from '@/features/hotlist/api'

vi.mock('@/components/Drawer.vue', () => ({
  default: {
    props: ['open'],
    template: '<div v-if="open"><slot name="hero" title-id="t" /><slot /><slot name="footer" /></div>',
  },
}))

const { default: EditRulesDrawer } = await import('@/features/hotlist/components/EditRulesDrawer.vue')

// 旧订阅：前 N 名只存在旧 top_n 里；类型标签在 Telegram 设的；地区后端不读；notify_new_items=false 为暂停中
const SUB: Subscription = {
  chat_id: 123,
  list_key: 'movie_weekly_best',
  filters: { notify_new_items: false, top_n: 10, auto_rules: { min_rating: 7, tag_white: ['动画'], region: 'jp' } },
}

let wrapper: VueWrapper | null = null
function mountDrawer(sub: Subscription = SUB) {
  wrapper = mount(EditRulesDrawer, { props: { open: true, sub, title: '一周口碑电影榜', prefChatId: 123 }, attachTo: document.body })
  return wrapper
}
const saveBtn = (w: VueWrapper) => w.findAll('button').find((b) => b.text() === '保存')!
const patchOf = (w: VueWrapper) => w.emitted('save')!.at(-1)![0] as { auto_rules: Record<string, unknown>; top_n: number | null }

afterEach(() => {
  wrapper?.unmount()
  wrapper = null
})

describe('EditRulesDrawer', () => {
  it('明确不限 auto_top_n:null 不读取残留旧 top_n，保存其他规则时清掉旧名次限制', async () => {
    const w = mountDrawer({ ...SUB, filters: { top_n: 50, auto_rules: { min_rating: 7, auto_top_n: null } } })
    expect((w.get('#editTopN').element as HTMLSelectElement).value).toBe('')
    await w.get('#editMinRating').setValue('9')
    await saveBtn(w).trigger('click')
    expect(patchOf(w).top_n).toBeNull()
    expect(patchOf(w).auto_rules).not.toHaveProperty('auto_top_n')
  })

  it('保留的不可编辑标签存在冲突时说明原因，不让禁用保存变成无提示', async () => {
    const w = mountDrawer({ ...SUB, filters: { auto_rules: { tag_white: ['动画'], tag_black: ['动画'] } } })
    await w.get('#editMinRating').setValue('9')
    expect(saveBtn(w).attributes('disabled')).toBeDefined()
    expect(w.text()).toContain('类型黑白名单不能包含相同关键词')
    expect(w.text()).toContain('Telegram')
  })

  it('列表同内容刷新不覆盖草稿；服务器改变规则或删除重建也保留打开时的完整快照与零版本', async () => {
    const sub = { ...SUB, rules_version: 0, generation: 'original' }
    const w = mountDrawer(sub)
    await w.get('#editMinRating').setValue('9')
    await w.setProps({ sub: { ...sub, filters: structuredClone(sub.filters) } })
    expect((w.get('#editMinRating').element as HTMLSelectElement).value).toBe('9')
    expect(w.get('.er-dirty').isVisible()).toBe(true)
    await w.setProps({ sub: { ...sub, rules_version: 4, generation: 'recreated', filters: { auto_rules: { min_rating: 8, tag_white: ['新标签'] } } } })
    await saveBtn(w).trigger('click')
    expect(patchOf(w).auto_rules).toEqual({ min_rating: 9, auto_top_n: 10, tag_white: ['动画'], region: 'jp' })
    expect(w.emitted('save')!.at(-1)![1]).toEqual({ expected_version: 0, expected_generation: 'original' })
  })

  it('同一订阅未修改时更新快照；切换会话或关闭重开重新初始化', async () => {
    const w = mountDrawer()
    const fresh = { ...SUB, rules_version: 2, generation: 'g', filters: { auto_rules: { min_rating: 8 } } }
    await w.setProps({ sub: fresh })
    expect((w.get('#editMinRating').element as HTMLSelectElement).value).toBe('8')
    await w.get('#editMinRating').setValue('9')
    await w.setProps({ sub: { ...fresh, chat_id: 456 } })
    expect((w.get('#editMinRating').element as HTMLSelectElement).value).toBe('8')
  })

  it('无效年份区间禁用保存并说明修正方式', async () => {
    const w = mountDrawer()
    await w.get('#editYearMin').setValue('2024')
    await w.get('#editYearMax').setValue('2020')
    expect(saveBtn(w).attributes('disabled')).toBeDefined()
    expect(w.text()).toContain('起始年份不能晚于结束年份')
    await saveBtn(w).trigger('click')
    expect(w.emitted('save')).toBeUndefined()
  })

  it('保存冲突保留草稿并提供需要确认的重新加载入口', async () => {
    const w = mountDrawer()
    await w.get('#editMinRating').setValue('9')
    await w.setProps({ saveError: '规则已变化，草稿已保留', conflict: true })
    expect((w.get('#editMinRating').element as HTMLSelectElement).value).toBe('9')
    expect(w.text()).toContain('草稿已保留')
    expect(saveBtn(w).attributes('disabled')).toBeDefined()
    await w.get('[data-action="reload-rules"]').trigger('click')
    expect(w.emitted('reload')).toHaveLength(1)
  })

  it('表单按订阅当前生效的规则初始化：前 N 名取旧 top_n 兜底；没改动不能保存', () => {
    const w = mountDrawer()
    expect((w.find('#editMinRating').element as HTMLSelectElement).value).toBe('7')
    expect((w.find('#editTopN').element as HTMLSelectElement).value).toBe('10')
    expect(saveBtn(w).attributes('disabled')).toBeDefined()
  })

  it('保存只覆盖表单管的字段，类型标签与地区原样保留', async () => {
    const w = mountDrawer()
    await w.find('#editMinRating').setValue('8')
    await saveBtn(w).trigger('click')

    expect(patchOf(w)).toEqual({ auto_rules: { min_rating: 8, auto_top_n: 10, tag_white: ['动画'], region: 'jp' }, top_n: 10 })
  })

  it('改回「全部」时发 top_n: null，并且不再带 auto_top_n', async () => {
    const w = mountDrawer()
    await w.find('#editTopN').setValue('')
    await saveBtn(w).trigger('click')

    expect(patchOf(w)).toHaveProperty('top_n', null)
    expect(patchOf(w).auto_rules).not.toHaveProperty('auto_top_n')
  })

  it('选具体名次时 top_n 与 auto_top_n 同步', async () => {
    const w = mountDrawer()
    await w.find('#editTopN').setValue('20')
    await saveBtn(w).trigger('click')

    expect(patchOf(w)).toHaveProperty('top_n', 20)
    expect(patchOf(w).auto_rules).toHaveProperty('auto_top_n', 20)
  })

  it('关掉再打开，没保存的改动作废', async () => {
    const w = mountDrawer()
    await w.find('#editMinRating').setValue('9')
    await w.setProps({ open: false })
    await w.setProps({ open: true })

    expect((w.find('#editMinRating').element as HTMLSelectElement).value).toBe('7')
    expect(saveBtn(w).attributes('disabled')).toBeDefined()
  })

  it('列出这里改不了、保存时原样保留的规则；暂停是订阅状态，不混在里面', () => {
    const w = mountDrawer()
    const kept = w.find('.er-kept')
    expect(kept.text()).toContain('类型含')
    expect(kept.text()).toContain('动画')
    expect(kept.text()).toContain('地区')
    expect(kept.text()).not.toContain('已暂停')
    w.unmount()

    const plain = mountDrawer({ chat_id: 123, list_key: 'tv_hot', filters: {} })
    expect(plain.find('.er-kept').exists()).toBe(false)
  })

  it('暂停中的订阅提示规则在恢复后才用于自动建订阅，手动补抓照常按规则走', () => {
    const w = mountDrawer()
    const note = w.get('.er-paused')
    expect(note.text()).toContain('这个订阅已暂停')
    expect(note.text()).toContain('恢复后')
    expect(note.text()).toContain('手动补抓')
    w.unmount()

    const active = mountDrawer({ ...SUB, filters: { ...SUB.filters, notify_new_items: true } })
    expect(active.find('.er-paused').exists()).toBe(false)
  })
})
