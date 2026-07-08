import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h, nextTick, ref } from 'vue'
import { useDialogA11y } from '@/composables/useDialogA11y'

const Harness = defineComponent({
  setup() {
    const root = ref<HTMLElement | null>(null)
    useDialogA11y({
      isOpen: () => true,
      container: root,
      onClose: () => undefined,
    })
    return () => h('div', { ref: root, tabindex: '-1' }, 'dialog')
  },
})

describe('useDialogA11y', () => {
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    document.documentElement.className = ''
    document.body.className = ''
    document.body.innerHTML = ''
  })

  it('does not throw from delayed focus retry after document is unavailable', async () => {
    vi.useFakeTimers()
    vi.spyOn(HTMLElement.prototype, 'focus').mockImplementation(() => undefined)

    mount(Harness, { attachTo: document.body })
    await nextTick()

    vi.stubGlobal('document', undefined)

    expect(() => vi.advanceTimersByTime(40)).not.toThrow()
  })
})
