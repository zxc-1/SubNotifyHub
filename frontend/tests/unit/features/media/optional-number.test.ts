import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h, nextTick, ref } from 'vue'
import OptionalNumber, { parseOptionalNumber } from '@/features/media/components/OptionalNumber.vue'

// 父组件拿 v-model 的值重新渲染，和真实用法一样
function host(initial: number | null) {
  const value = ref<number | null>(initial)
  const Host = defineComponent({
    setup: () => () =>
      h(OptionalNumber, {
        modelValue: value.value,
        label: '验链间隔',
        placeholder: '按全局（1）',
        'data-field': 'interval_seconds',
        'onUpdate:modelValue': (next: number | null) => (value.value = next),
      }),
  })
  const w = mount(Host)
  return { input: w.find<HTMLInputElement>('input[data-field="interval_seconds"]'), value }
}

describe('可以空着的数字', () => {
  it('一个字一个字打 0.5：小数点不会被吞掉', async () => {
    const { input, value } = host(null)
    await input.setValue('0')
    await input.setValue('0.')
    expect(input.element.value).toBe('0.')
    expect(value.value).toBe(0)
    await input.setValue('0.5')
    expect(value.value).toBe(0.5)
    expect(input.attributes('aria-label')).toBe('验链间隔')
    expect(input.attributes('placeholder')).toBe('按全局（1）')
  })

  it('填的不是数字时输入框留着原样，发出 NaN 交给校验；清空是 null', async () => {
    const { input, value } = host(3)
    await input.setValue('.')
    expect(input.element.value).toBe('.')
    expect(Number.isNaN(value.value)).toBe(true)
    await input.setValue('abc')
    expect(input.element.value).toBe('abc')
    await input.setValue('  ')
    expect(value.value).toBeNull()
  })

  it('外面改了值（撤销、恢复默认）才重写输入框', async () => {
    const { input, value } = host(20)
    expect(input.element.value).toBe('20')
    value.value = null
    await nextTick()
    expect(input.element.value).toBe('')
    value.value = 0.5
    await nextTick()
    expect(input.element.value).toBe('0.5')
  })

  it('读数：空着是 null，不是数字是 NaN', () => {
    expect(parseOptionalNumber('')).toBeNull()
    expect(parseOptionalNumber(' 12 ')).toBe(12)
    expect(parseOptionalNumber('1e2')).toBe(100)
    expect(Number.isNaN(parseOptionalNumber('1,5'))).toBe(true)
    // 后端不收无穷大（allow_inf_nan=False），当成填错
    expect(Number.isNaN(parseOptionalNumber('Infinity'))).toBe(true)
  })
})
