import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h, nextTick, ref } from 'vue'
import KeywordsInput, { splitWords } from '@/features/subscriptions/components/KeywordsInput.vue'

// 父组件拿 v-model 的词重新渲染，和真实用法一样
function host(initial: string[]) {
  const words = ref(initial)
  const Host = defineComponent({
    setup: () => () =>
      h(KeywordsInput, {
        modelValue: words.value,
        label: '搜索关键词',
        'data-field': 'keywords',
        'onUpdate:modelValue': (next: string[]) => (words.value = next),
      }),
  })
  const w = mount(Host)
  return { input: w.find<HTMLInputElement>('input[data-field="keywords"]'), words }
}

describe('用逗号分开的几个词', () => {
  it('打逗号不会被吞掉：输入框留着打的字，v-model 是拆好的词', async () => {
    const { input, words } = host([])
    await input.setValue('老白,')
    expect(input.element.value).toBe('老白,')
    expect(words.value).toEqual(['老白'])
    await input.setValue('老白，杰西、 ')
    expect(input.element.value).toBe('老白，杰西、 ')
    expect(words.value).toEqual(['老白', '杰西'])
    expect(input.attributes('aria-label')).toBe('搜索关键词')
  })

  it('外面改了值（撤销、恢复默认）才重写输入框', async () => {
    const { input, words } = host(['老白'])
    expect(input.element.value).toBe('老白')
    words.value = []
    await nextTick()
    expect(input.element.value).toBe('')
    words.value = ['Breaking Bad', '绝命毒师']
    await nextTick()
    expect(input.element.value).toBe('Breaking Bad, 绝命毒师')
  })

  it('认中英文逗号和顿号，去掉空的和两头的空格', () => {
    expect(splitWords(' a ,，b、、 c ')).toEqual(['a', 'b', 'c'])
    expect(splitWords('   ')).toEqual([])
  })
})
