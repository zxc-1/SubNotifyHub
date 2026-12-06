import { afterEach, describe, expect, it } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import ValuePicker from '@/features/subscriptions/smartDirs/components/ValuePicker.vue'

const OPTIONS = [
  { value: 'JP', label: '日本' },
  { value: 'KR', label: '韩国' },
  { value: 'US', label: 'United States' },
]

let wrapper: VueWrapper | null = null
function mountIt(props: Record<string, unknown> = {}) {
  wrapper = mount(ValuePicker, {
    props: {
      modelValue: [],
      options: OPTIONS,
      label: '地区',
      'onUpdate:modelValue': (value: string[]) => wrapper?.setProps({ modelValue: value }),
      ...props,
    },
  })
  return wrapper
}
const values = (w: VueWrapper) => (w.props() as { modelValue: string[] }).modelValue

async function type(w: VueWrapper, text: string, key?: string) {
  const input = w.find('input')
  ;(input.element as HTMLInputElement).value = text
  await input.trigger('input')
  if (key) await input.trigger('keydown', { key })
}

describe('条件值输入', () => {
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
  })

  it('已选的值显示字典里的名字，点 × 去掉', async () => {
    const w = mountIt({ modelValue: ['JP', 'XX'] })
    expect(w.findAll('.vp-chip').map((c) => c.text().replace('×', '').trim())).toEqual([
      '日本',
      'XX',
    ])
    await w.find('button[aria-label="去掉「日本」"]').trigger('click')
    expect(values(w)).toEqual(['XX'])
  })

  it('回车加一个：名字、代码都认（不分大小写），存的是代码；重复的不加', async () => {
    const w = mountIt()
    await type(w, '日本', 'Enter')
    await type(w, 'kr', 'Enter')
    await type(w, 'united states', 'Enter')
    await type(w, 'JP', 'Enter')
    expect(values(w)).toEqual(['JP', 'KR', 'US'])
    expect((w.find('input').element as HTMLInputElement).value).toBe('')
  })

  it('从建议里选中一项（「名字（代码）」）马上加上', async () => {
    const w = mountIt()
    expect(w.findAll('datalist option').map((o) => o.attributes('value'))).toContain('日本（JP）')
    await type(w, '韩国（KR）')
    expect(values(w)).toEqual(['KR'])
  })

  it('字典里没有的不加，写明原因，输入框留着方便改', async () => {
    const w = mountIt()
    await type(w, '火星', 'Enter')
    expect(values(w)).toEqual([])
    expect(w.find('[role="alert"]').text()).toBe('列表里没有「火星」')
    expect((w.find('input').element as HTMLInputElement).value).toBe('火星')
    await type(w, '日')
    expect(w.find('[role="alert"]').exists()).toBe(false)
  })

  it('逗号后面的值已经选过：不重复加，输入框也清掉', async () => {
    const w = mountIt({ modelValue: ['JP'] })
    await type(w, '日本，')
    expect(values(w)).toEqual(['JP'])
    expect((w.find('input').element as HTMLInputElement).value).toBe('')
  })

  it('逗号（含中文逗号、顿号）一次加多个，最后没打完的留在输入框', async () => {
    const w = mountIt()
    await type(w, '日本，韩国、U')
    expect(values(w)).toEqual(['JP', 'KR'])
    expect((w.find('input').element as HTMLInputElement).value).toBe('U')
  })

  it('没有字典时按 parse 认值', async () => {
    const parse = (entry: string) =>
      /^\d{4}$/.test(entry) ? { value: entry } : { error: '年份写成 2020' }
    const w = mountIt({ options: null, parse })
    expect(w.find('datalist').exists()).toBe(false)
    await type(w, '2020', 'Enter')
    await type(w, '去年', 'Enter')
    expect(values(w)).toEqual(['2020'])
    expect(w.find('[role="alert"]').text()).toBe('年份写成 2020')
  })

  it('输入框空着按退格删掉最后一个；离开输入框时把打了的加上', async () => {
    const w = mountIt({ modelValue: ['JP', 'KR'] })
    await w.find('input').trigger('keydown', { key: 'Backspace' })
    expect(values(w)).toEqual(['JP'])
    // 还有字时退格只删字
    await type(w, 'u', 'Backspace')
    expect(values(w)).toEqual(['JP'])
    await type(w, 'us')
    await w.find('input').trigger('blur')
    expect(values(w)).toEqual(['JP', 'US'])
  })

  it('不能改时输入框和 × 都不能点', () => {
    const w = mountIt({ modelValue: ['JP'], disabled: true })
    expect(w.find('input').attributes('disabled')).toBeDefined()
    expect(w.find('.vp-chip button').attributes('disabled')).toBeDefined()
  })
})
