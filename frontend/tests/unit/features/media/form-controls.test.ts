import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import TriState from '@/features/media/components/TriState.vue'
import ByteSize from '@/features/media/components/ByteSize.vue'
import CronField from '@/features/media/components/CronField.vue'
import OrderedToggleList from '@/features/media/components/OrderedToggleList.vue'
import { GIB, MIB, joinBytes, splitBytes } from '@/features/media/byteSize'

describe('TriState：跟随默认 / 自定义 / 关闭', () => {
  it('两项时只有跟随默认和自定义；点哪项发哪项', async () => {
    const w = mount(TriState, { props: { modelValue: 'default', label: '质量' } })
    const options = w.findAll('[role="radio"]')
    expect(options.map((o) => o.text())).toEqual(['跟随默认', '自定义'])
    expect(options[0].attributes('aria-checked')).toBe('true')
    await options[1].trigger('click')
    expect(w.emitted('update:modelValue')).toEqual([['custom']])
    expect(w.find('[role="radiogroup"]').attributes('aria-label')).toBe('质量')
  })

  it('给了第三项的说法就多一项（例如搜索来源的「不搜索」）', async () => {
    const w = mount(TriState, { props: { modelValue: 'custom', offLabel: '不搜索' } })
    const options = w.findAll('[role="radio"]')
    expect(options.map((o) => o.text())).toEqual(['跟随默认', '自定义', '不搜索'])
    await options[2].trigger('click')
    expect(w.emitted('update:modelValue')).toEqual([['off']])
  })
})

describe('字节数：GiB / MiB 按 2³⁰、2²⁰ 精确换算', () => {
  it('拆成数字和单位：够 1 GiB 用 GiB，不够用 MiB；null 是空', () => {
    expect(splitBytes(null)).toEqual({ value: '', unit: 'GiB' })
    expect(splitBytes(1.5 * GIB)).toEqual({ value: '1.5', unit: 'GiB' })
    expect(splitBytes(100 * MIB)).toEqual({ value: '100', unit: 'MiB' })
    expect(splitBytes(0)).toEqual({ value: '0', unit: 'MiB' })
  })

  it('合回字节数：空是 null，负数和不是数字的算填错', () => {
    expect(joinBytes('', 'GiB')).toBeNull()
    expect(joinBytes('1.5', 'GiB')).toBe(1610612736)
    expect(joinBytes('100', 'MiB')).toBe(104857600)
    expect(joinBytes('-1', 'GiB')).toBe('invalid')
    expect(joinBytes('abc', 'MiB')).toBe('invalid')
  })

  it('输入框：改数字、换单位都发字节数；填错不发并提示；悬停看原始字节数', async () => {
    const w = mount(ByteSize, { props: { modelValue: 2 * GIB, label: '最小文件' } })
    const input = w.find('input')
    expect(input.element.value).toBe('2')
    expect(w.find('.bs').attributes('title')).toBe('2147483648 字节')
    await input.setValue('3')
    await w.find('select').setValue('MiB')
    expect(w.emitted('update:modelValue')).toEqual([[3 * GIB], [3 * MIB]])
    await input.setValue('-2')
    expect(w.emitted('update:modelValue')).toHaveLength(2)
    expect(w.find('[role="alert"]').text()).toContain('不小于 0')
    await input.setValue('')
    expect(w.emitted('update:modelValue')?.at(-1)).toEqual([null])
  })

  it('外面改了值就跟着显示；自己发出去的值回来时不重排输入', async () => {
    const w = mount(ByteSize, { props: { modelValue: null } })
    await w.setProps({ modelValue: 512 * MIB })
    expect(w.find('input').element.value).toBe('512')
    expect(w.find('select').element.value).toBe('MiB')
    await w.find('input').setValue('1024')
    await w.setProps({ modelValue: 1024 * MIB })
    // 1024 MiB 正好是 1 GiB，但用户是按 MiB 填的，不要跳成「1 GiB」
    expect(w.find('input').element.value).toBe('1024')
    expect(w.find('select').element.value).toBe('MiB')
  })
})

describe('CronField：预设加原始表达式', () => {
  it('值等于某个预设时选中它；选别的预设发对应的表达式', async () => {
    const w = mount(CronField, { props: { modelValue: '0 */6 * * *' } })
    const select = w.find<HTMLSelectElement>('select')
    expect(select.element.value).toBe('0 */6 * * *')
    expect(w.find('input').exists()).toBe(false)
    await select.setValue('0 3 * * *')
    expect(w.emitted('update:modelValue')).toEqual([['0 3 * * *']])
  })

  it('不是预设的值显示成自定义，可以改原始表达式；不是 5 段的不发并提示', async () => {
    const w = mount(CronField, { props: { modelValue: '15 1 * * 1' } })
    expect(w.find<HTMLSelectElement>('select').element.value).toBe('custom')
    const input = w.find('input')
    expect(input.element.value).toBe('15 1 * * 1')
    await input.setValue('30 2 * * *')
    expect(w.emitted('update:modelValue')).toEqual([['30 2 * * *']])
    await input.setValue('30 2 *')
    expect(w.emitted('update:modelValue')).toHaveLength(1)
    expect(w.find('[role="alert"]').text()).toContain('5 段')
  })

  it('下次运行时间只显示后端给的，没有时写保存后由后端算', async () => {
    const w = mount(CronField, {
      props: { modelValue: '0 */6 * * *', nextRunAt: null, timezone: 'Asia/Shanghai' },
    })
    expect(w.find('[data-test="cron-next"]').text()).toBe(
      '保存后按 Asia/Shanghai 时区算下次运行时间',
    )
    await w.setProps({ nextRunAt: '2026-12-04T16:00:00Z' })
    expect(w.find('[data-test="cron-next"]').text()).toContain('下次运行')
  })

  it('默认值这类没有下次运行的地方可以不写下次运行', () => {
    const w = mount(CronField, { props: { modelValue: '0 */6 * * *', hideNext: true } })
    expect(w.find('[data-test="cron-next"]').exists()).toBe(false)
  })
})

describe('OrderedToggleList：可排序、可逐项启停', () => {
  const items = [
    { id: 'tg_public', label: 'TG 公开频道', enabled: true },
    { id: 'pansou', label: '盘搜', enabled: true },
    { id: 're0', label: 'HDHive', enabled: false, hint: '全局停用，开了也不会用' },
  ]

  it('上移、下移交换位置；第一项不能上移，最后一项不能下移', async () => {
    const w = mount(OrderedToggleList, { props: { modelValue: items, label: '搜索来源' } })
    const up = w.findAll('[data-move="up"]')
    const down = w.findAll('[data-move="down"]')
    expect(up[0].attributes('disabled')).toBeDefined()
    expect(down[2].attributes('disabled')).toBeDefined()
    await up[1].trigger('click')
    const [moved] = w.emitted('update:modelValue')![0] as [typeof items]
    expect(moved.map((i) => i.id)).toEqual(['pansou', 'tg_public', 're0'])
    expect(up[1].attributes('aria-label')).toBe('上移 盘搜')
  })

  it('开关切换单项启用；提示写在那一项后面', async () => {
    const w = mount(OrderedToggleList, { props: { modelValue: items } })
    await w.findAll('input[role="switch"]')[2].setValue(true)
    const [next] = w.emitted('update:modelValue')![0] as [typeof items]
    expect(next.map((i) => i.enabled)).toEqual([true, true, true])
    expect(w.find('[data-item="re0"]').text()).toContain('全局停用，开了也不会用')
  })
})
