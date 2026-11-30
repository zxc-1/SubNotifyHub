import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { useAppStore } from '@/stores/app'

// 颜色过渡只在切主题的那一下生效：常驻的 `* { transition: color… }` 会盖掉组件自己的
// transform / opacity 过渡（浅色和 spark 皮肤下海报悬浮、封面放大都变成瞬切）。
describe('app store · theme switching class', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    localStorage.clear()
    document.documentElement.className = ''
    document.documentElement.removeAttribute('data-theme')
    document.documentElement.removeAttribute('data-skin')
    setActivePinia(createPinia())
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('does not mark the first paint as a theme switch', async () => {
    useAppStore()
    await nextTick()
    expect(document.documentElement.classList.contains('theme-switching')).toBe(false)
  })

  it('marks the document while the theme changes, then clears it', async () => {
    const store = useAppStore()
    await nextTick()
    store.toggleTheme()
    await nextTick()
    expect(document.documentElement.getAttribute('data-theme')).toBe('light')
    expect(document.documentElement.classList.contains('theme-switching')).toBe(true)
    vi.advanceTimersByTime(600)
    expect(document.documentElement.classList.contains('theme-switching')).toBe(false)
  })

  it('restarts the window on rapid toggles instead of clearing early', async () => {
    const store = useAppStore()
    await nextTick()
    store.toggleTheme()
    await nextTick()
    vi.advanceTimersByTime(300)
    store.toggleTheme()
    await nextTick()
    vi.advanceTimersByTime(300)
    expect(document.documentElement.classList.contains('theme-switching')).toBe(true)
    vi.advanceTimersByTime(300)
    expect(document.documentElement.classList.contains('theme-switching')).toBe(false)
  })

  it('treats a skin change that flips the effective theme as a switch', async () => {
    const store = useAppStore()
    await nextTick()
    store.toggleSkin()
    await nextTick()
    expect(document.documentElement.classList.contains('theme-switching')).toBe(true)
  })
})
