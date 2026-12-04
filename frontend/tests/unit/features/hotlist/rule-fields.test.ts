// 规则表单：只写偏离缺省的值，回到缺省就删键（与 douban_hotlist/rules.py read_auto_rules 对齐）；
// 提示文字如实反映后端判断（扫描窗口、无评分只在设了最低评分时起作用、年份起止颠倒）。

import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import RuleFields from '@/features/hotlist/components/RuleFields.vue'
import type { AutoRules } from '@/features/hotlist/api'

function mountFields(rules: AutoRules, extra: Record<string, unknown> = {}) {
  return mount(RuleFields, { props: { rules, idPrefix: 'df', ...extra }, attachTo: document.body })
}
const lastSet = (w: ReturnType<typeof mountFields>) => w.emitted('set')!.at(-1)

describe('RuleFields', () => {
  it.each([
    [{ min_rating: 11 }, '评分必须在 0–10 之间'],
    [{ auto_top_n: 101 }, '前 N 名必须是 1–100 的整数'],
    [{ year_min: 0 }, '年份必须是 1–9999 的整数'],
    [{ year_max: 2020.5 }, '年份必须是 1–9999 的整数'],
    [{ kw_white: ['科幻'], kw_black: ['科幻'] }, '标题黑白名单不能包含相同关键词'],
  ])('无效旧规则显示后端同等范围的错误：%j', (rules, message) => {
    const w = mountFields(rules as AutoRules)
    expect(w.get('[role="alert"]').text()).toContain(message)
    w.unmount()
  })

  it('评分 / 前 N 名 / 年份以数字写入，选回「不限」删键', async () => {
    const w = mountFields({ min_rating: 7.5 })
    expect((w.find('#dfMinRating').element as HTMLSelectElement).value).toBe('7.5')

    await w.find('#dfMinRating').setValue('8')
    expect(lastSet(w)).toEqual(['min_rating', 8])
    await w.find('#dfMinRating').setValue('')
    expect(lastSet(w)).toEqual(['min_rating', undefined])
    await w.find('#dfTopN').setValue('20')
    expect(lastSet(w)).toEqual(['auto_top_n', 20])
    await w.find('#dfYearMin').setValue('2020')
    expect(lastSet(w)).toEqual(['year_min', 2020])
    w.unmount()
  })

  it('预设选项：评分 6–9 分，前 N 名到 100（后端扫描窗口上限）；首项都是「不限」', () => {
    const w = mountFields({})
    const values = (id: string) => w.findAll(`#${id} option`).map((o) => (o.element as HTMLOptionElement).value)
    expect(values('dfMinRating')).toEqual(['', '6', '6.5', '7', '7.5', '8', '8.5', '9'])
    expect(values('dfTopN')).toEqual(['', '5', '10', '20', '30', '50', '100'])
    w.unmount()
  })

  it('预设之外的旧值补进选项，下拉框不显示成「不限」', () => {
    const w = mountFields({ min_rating: 7.3, auto_top_n: 15, year_min: 1940 })
    expect((w.find('#dfMinRating').element as HTMLSelectElement).value).toBe('7.3')
    expect((w.find('#dfTopN').element as HTMLSelectElement).value).toBe('15')
    expect((w.find('#dfYearMin').element as HTMLSelectElement).value).toBe('1940')
    w.unmount()
  })

  it('两个开关只在偏离缺省时写值：拦截无评分写 true，详情缺失放行写 false', async () => {
    const w = mountFields({ min_rating: 7 })
    const unrated = w.find('#dfBlockUnrated')
    const strict = w.find('#dfStrict')
    expect((unrated.element as HTMLInputElement).checked).toBe(false)
    expect((strict.element as HTMLInputElement).checked).toBe(true)

    await unrated.setValue(true)
    expect(lastSet(w)).toEqual(['block_unrated', true])
    await unrated.setValue(false)
    expect(lastSet(w)).toEqual(['block_unrated', undefined])
    await strict.setValue(false)
    expect(lastSet(w)).toEqual(['strict_meta', false])
    await strict.setValue(true)
    expect(lastSet(w)).toEqual(['strict_meta', undefined])
    w.unmount()
  })

  it('类型分段：选中态用 aria-pressed，「不限」删键', async () => {
    const w = mountFields({ media: 'movie' })
    const pressed = () => w.findAll('#dfMedia button').filter((b) => b.attributes('aria-pressed') === 'true').map((b) => b.text())
    expect(pressed()).toEqual(['电影'])

    await w.find('#dfMedia [data-value="tv"]').trigger('click')
    expect(lastSet(w)).toEqual(['media', 'tv'])
    await w.find('#dfMedia [data-value=""]').trigger('click')
    expect(lastSet(w)).toEqual(['media', undefined])
    w.unmount()
  })

  it('关键词回车添加，删光后删键', async () => {
    const w = mountFields({ kw_black: ['预告'] })
    const input = w.find('#dfKwBlack')
    await input.setValue('花絮')
    await input.trigger('keydown', { key: 'Enter' })
    expect(lastSet(w)).toEqual(['kw_black', ['预告', '花絮']])

    await w.find('button[aria-label="移除「预告」"]').trigger('click')
    expect(lastSet(w)).toEqual(['kw_black', undefined])
    w.unmount()
  })

  it('扫描窗口提示按订阅自己的 page_size；前 N 名小于窗口时说明只给前 N 名建订阅', () => {
    expect(mountFields({}).find('#dfTopNHint').text()).toBe('每次检查扫描前 20 名')
    expect(mountFields({ auto_top_n: 10 }, { pageSize: 50 }).find('#dfTopNHint').text()).toBe('每次检查扫描前 50 名，只给前 10 名建订阅')
    expect(mountFields({ auto_top_n: 80 }).find('#dfTopNHint').text()).toBe('每次检查扫描前 80 名')
  })

  it('没设最低评分时「拦截无评分」不起作用，开着要警示；年份起止颠倒要警示', () => {
    const idle = mountFields({ block_unrated: true })
    expect(idle.find('#dfBlockUnratedHint').text()).toBe('没设最低评分，这一项不起作用')
    expect(idle.find('#dfBlockUnratedHint').classes()).toContain('is-warn')

    const inverted = mountFields({ year_min: 2024, year_max: 2020 })
    expect(inverted.find('#dfYearHint').classes()).toContain('is-warn')
    expect(inverted.find('#dfYearMin').attributes('aria-invalid')).toBe('true')
  })

  it('卡片版分组标题是 h2，抽屉版是 h3', () => {
    expect(mountFields({}).findAll('h2').map((h) => h.text())).toEqual(['质量门槛', '范围', '标题关键词'])
    const plain = mountFields({}, { variant: 'plain', idPrefix: 'edit' })
    expect(plain.findAll('h2')).toHaveLength(0)
    expect(plain.findAll('h3')).toHaveLength(3)
    expect(plain.find('#editMinRating').exists()).toBe(true)
  })
})
