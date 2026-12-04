import { afterEach, describe, expect, it } from 'vitest'
import { defineComponent } from 'vue'
import { mount, type VueWrapper } from '@vue/test-utils'
import { useGlobalKeyboard } from '@/composables/useKeyboard'
import { useConfirm } from '@/composables/useConfirm'

let wrapper: VueWrapper | null = null

afterEach(() => {
  const { state, answer } = useConfirm()
  if (state.open) answer(false)
  wrapper?.unmount()
  wrapper = null
})

describe('useGlobalKeyboard', () => {
  it('Esc 关掉确认框按「关掉」算，不当成点了取消', async () => {
    wrapper = mount(defineComponent({ setup: () => useGlobalKeyboard(), template: '<div />' }))
    const result = useConfirm().choose({ message: '三选一', cancelText: '另一种做法' })

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))

    await expect(result).resolves.toBe('dismiss')
  })
})
