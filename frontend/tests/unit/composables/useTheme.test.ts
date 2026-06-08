import { describe, it, expect, beforeEach } from 'vitest'
import { nextTick } from 'vue'
import { setActivePinia, createPinia } from 'pinia'
import { useTheme } from '@/composables/useTheme'
import { useAppStore } from '@/stores/app'
import { ACCENT_PALETTE } from '@/design/tokens'

describe('useTheme', () => {
  beforeEach(() => {
    localStorage.clear()
    setActivePinia(createPinia())
  })

  it('exposes theme/accent refs from app store', () => {
    const t = useTheme()
    expect(['dark', 'light']).toContain(t.theme.value)
    expect(typeof t.accentIndex.value).toBe('number')
    expect(t.accent.value).toBe(ACCENT_PALETTE[t.accentIndex.value])
  })

  it('toggleTheme flips dark ↔ light and persists to localStorage', async () => {
    const t = useTheme()
    const initial = t.theme.value
    t.toggleTheme()
    await nextTick()
    expect(t.theme.value).not.toBe(initial)
    expect(localStorage.getItem('snh_theme')).toBe(t.theme.value)
    expect(document.documentElement.getAttribute('data-theme')).toBe(t.theme.value)
  })

  it('cycleAccent advances index modulo palette length', async () => {
    const store = useAppStore()
    store.setAccent(0)
    await nextTick()
    const t = useTheme()
    t.cycleAccent()
    await nextTick()
    expect(t.accentIndex.value).toBe(1 % ACCENT_PALETTE.length)
    for (let i = 0; i < ACCENT_PALETTE.length; i++) t.cycleAccent()
    await nextTick()
    expect(t.accentIndex.value).toBeLessThan(ACCENT_PALETTE.length)
  })

  it('setAccent clamps out-of-range values', async () => {
    const t = useTheme()
    t.setAccent(-1)
    await nextTick()
    expect(t.accentIndex.value).toBeGreaterThanOrEqual(0)
    t.setAccent(ACCENT_PALETTE.length + 100)
    await nextTick()
    expect(t.accentIndex.value).toBeLessThan(ACCENT_PALETTE.length)
  })

  it('exposes skin ref and toggleSkin flipping classic ↔ spark', async () => {
    const t = useTheme()
    expect(t.skin.value).toBe('classic')
    t.toggleSkin()
    await nextTick()
    expect(t.skin.value).toBe('spark')
  })
})
