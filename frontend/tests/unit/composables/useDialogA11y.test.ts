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

    const wrapper = mount(Harness, { attachTo: document.body })
    await nextTick()

    wrapper.unmount()
    vi.stubGlobal('document', undefined)

    expect(() => vi.advanceTimersByTime(40)).not.toThrow()
  })

  it('restores focus without scrolling the opener back into view', async () => {
    const open = ref(false)
    const Harness = defineComponent({
      setup() {
        const root = ref<HTMLElement | null>(null)
        useDialogA11y({
          isOpen: () => open.value,
          container: root,
          onClose: () => undefined,
        })
        return () => h('div', { ref: root, tabindex: '-1' }, 'dialog')
      },
    })

    const trigger = document.createElement('button')
    trigger.textContent = 'open'
    document.body.appendChild(trigger)
    trigger.focus()

    const wrapper = mount(Harness, { attachTo: document.body })

    open.value = true
    await nextTick()

    const focusSpy = vi.spyOn(trigger, 'focus')

    open.value = false
    await nextTick()

    expect(focusSpy).toHaveBeenCalledWith({ preventScroll: true })
    expect(document.activeElement).toBe(trigger)
    wrapper.unmount()
  })

  it('restores the document scroll position after modal scroll locking', async () => {
    const open = ref(false)
    const Harness = defineComponent({
      setup() {
        const root = ref<HTMLElement | null>(null)
        useDialogA11y({
          isOpen: () => open.value,
          container: root,
          onClose: () => undefined,
        })
        return () => h('div', { ref: root, tabindex: '-1' }, 'dialog')
      },
    })

    Object.defineProperty(window, 'scrollY', { configurable: true, value: 640 })
    const scrollTo = vi.spyOn(window, 'scrollTo').mockImplementation(() => undefined)
    const wrapper = mount(Harness, { attachTo: document.body })

    open.value = true
    await nextTick()
    // 模拟浏览器在切换 overflow 时把滚动根重置到顶部。
    Object.defineProperty(window, 'scrollY', { configurable: true, value: 0 })
    open.value = false
    await nextTick()

    expect(scrollTo).toHaveBeenLastCalledWith({ left: 0, top: 640, behavior: 'auto' })
    wrapper.unmount()
  })

  it('locks the body in place while open so the background cannot jump', async () => {
    const open = ref(false)
    const Harness = defineComponent({
      setup() {
        const root = ref<HTMLElement | null>(null)
        useDialogA11y({
          isOpen: () => open.value,
          container: root,
          onClose: () => undefined,
        })
        return () => h('div', { ref: root, tabindex: '-1' }, 'dialog')
      },
    })

    Object.defineProperty(window, 'scrollY', { configurable: true, value: 640 })
    const wrapper = mount(Harness, { attachTo: document.body })
    open.value = true
    await nextTick()

    expect(document.body.style.position).toBe('fixed')
    expect(document.body.style.top).toBe('-640px')

    open.value = false
    await nextTick()
    expect(document.body.style.position).toBe('')
    expect(document.body.style.top).toBe('')
    wrapper.unmount()
  })

  it('keeps a shared scroll lock until the last nested dialog closes', async () => {
    const firstOpen = ref(false)
    const secondOpen = ref(false)
    const Dialog = (isOpen: typeof firstOpen) =>
      defineComponent({
        setup() {
          const root = ref<HTMLElement | null>(null)
          useDialogA11y({ isOpen: () => isOpen.value, container: root, onClose: () => undefined })
          return () => h('div', { ref: root, tabindex: '-1' }, 'dialog')
        },
      })

    Object.defineProperty(window, 'scrollY', { configurable: true, value: 320 })
    const first = mount(Dialog(firstOpen), { attachTo: document.body })
    const second = mount(Dialog(secondOpen), { attachTo: document.body })
    firstOpen.value = true
    await nextTick()
    secondOpen.value = true
    await nextTick()

    firstOpen.value = false
    await nextTick()
    expect(document.body.style.position).toBe('fixed')

    secondOpen.value = false
    await nextTick()
    expect(document.body.style.position).toBe('')
    first.unmount()
    second.unmount()
  })
})
