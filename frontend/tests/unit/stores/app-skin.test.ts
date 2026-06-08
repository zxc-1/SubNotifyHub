import { describe, it, expect, beforeEach } from 'vitest'
import { nextTick } from 'vue'
import { setActivePinia, createPinia } from 'pinia'
import { useAppStore } from '@/stores/app'
import { STORAGE_KEYS } from '@/design/tokens'

// 皮肤开关契约：classic/spark 持久化到 snh_skin，并同步到 data-skin。
describe('app store · skin', () => {
  beforeEach(() => {
    localStorage.clear()
    document.documentElement.removeAttribute('data-skin')
    document.documentElement.removeAttribute('data-theme')
    setActivePinia(createPinia())
  })

  it('defaults to classic skin', () => {
    const store = useAppStore()
    expect(store.skin).toBe('classic')
  })

  it('STORAGE_KEYS exposes skin key', () => {
    expect(STORAGE_KEYS.skin).toBe('snh_skin')
  })

  it('toggleSkin flips classic ↔ spark and persists key + data-skin', async () => {
    const store = useAppStore()
    expect(store.skin).toBe('classic')
    store.toggleSkin()
    await nextTick()
    expect(store.skin).toBe('spark')
    expect(localStorage.getItem(STORAGE_KEYS.skin)).toBe('spark')
    expect(document.documentElement.getAttribute('data-skin')).toBe('spark')
    store.toggleSkin()
    await nextTick()
    expect(store.skin).toBe('classic')
    expect(localStorage.getItem(STORAGE_KEYS.skin)).toBe('classic')
    expect(document.documentElement.getAttribute('data-skin')).toBe('classic')
  })

  it('spark skin forces effectiveTheme=light and writes data-theme=light', async () => {
    const store = useAppStore()
    store.theme = 'dark'
    await nextTick()
    store.toggleSkin() // → spark
    await nextTick()
    expect(store.effectiveTheme).toBe('light')
    expect(document.documentElement.getAttribute('data-theme')).toBe('light')
  })

  it('does not pollute base theme: snh_theme keeps user value under spark, restores on switch back', async () => {
    const store = useAppStore()
    store.theme = 'dark'
    await nextTick()
    store.toggleSkin() // → spark, effective light
    await nextTick()
    // 基础 theme 偏好不被 spark 的强制 light 污染
    expect(store.theme).toBe('dark')
    expect(localStorage.getItem(STORAGE_KEYS.theme)).toBe('dark')
    store.toggleSkin() // → classic, 还原
    await nextTick()
    expect(store.effectiveTheme).toBe('dark')
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark')
  })

  it('classic skin keeps effectiveTheme === theme (regression guard)', async () => {
    const store = useAppStore()
    store.theme = 'light'
    await nextTick()
    expect(store.skin).toBe('classic')
    expect(store.effectiveTheme).toBe('light')
    store.theme = 'dark'
    await nextTick()
    expect(store.effectiveTheme).toBe('dark')
  })

  it('initializes skin from localStorage', () => {
    localStorage.setItem(STORAGE_KEYS.skin, 'spark')
    setActivePinia(createPinia())
    const store = useAppStore()
    expect(store.skin).toBe('spark')
  })

  it('syncs skin across tabs via storage event', async () => {
    const store = useAppStore()
    expect(store.skin).toBe('classic')
    window.dispatchEvent(
      new StorageEvent('storage', { key: STORAGE_KEYS.skin, newValue: 'spark' }),
    )
    await nextTick()
    expect(store.skin).toBe('spark')
  })
})
