// stores/app.ts —— 全局应用状态：主题、accent、sync、全局刷新事件

import { defineStore } from 'pinia'
import { ref, computed, watch } from 'vue'
import {
  ACCENT_PALETTE,
  applyAccentVars,
  normalizeAccentIndex,
  STORAGE_KEYS,
  type Skin,
  type Theme,
} from '@/design/tokens'

declare global {
  interface Window {
    __APP_CONFIG__?: {
      csrf?: string
      user?: { name?: string; avatar?: string } | null
      must_change_password?: boolean
    }
  }
}

export const useAppStore = defineStore('app', () => {
  const initialTheme: Theme =
    (localStorage.getItem(STORAGE_KEYS.theme) as Theme | null) === 'light' ? 'light' : 'dark'
  const initialAccent = normalizeAccentIndex(Number(localStorage.getItem(STORAGE_KEYS.accent) || 0))

  const initialSkin: Skin =
    localStorage.getItem(STORAGE_KEYS.skin) === 'spark' ? 'spark' : 'classic'

  const theme = ref<Theme>(initialTheme)
  const accentIndex = ref<number>(initialAccent)
  const skin = ref<Skin>(initialSkin)
  const lastSyncTs = ref<number>(Date.now())
  const user = ref(window.__APP_CONFIG__?.user ?? null)

  const accent = computed(() => ACCENT_PALETTE[accentIndex.value])
  // spark 皮肤强制浅色;经典皮肤沿用用户基础明/暗偏好
  const effectiveTheme = computed<Theme>(() => (skin.value === 'spark' ? 'light' : theme.value))

  // 落 data-theme 用 effectiveTheme;但 localStorage 仍写用户基础 theme,
  // 避免 spark 的强制 light 污染偏好,保证切回 classic 能还原。
  // 切换时给 <html> 挂一会儿 .theme-switching，颜色才渐变（base.css）；首屏直接落值不过渡
  let themeSwitchTimer: number | undefined
  watch(
    effectiveTheme,
    (v, prev) => {
      const root = document.documentElement
      if (prev !== undefined && prev !== v) {
        root.classList.add('theme-switching')
        window.clearTimeout(themeSwitchTimer)
        themeSwitchTimer = window.setTimeout(() => root.classList.remove('theme-switching'), 500)
      }
      root.setAttribute('data-theme', v)
    },
    { immediate: true },
  )
  watch(
    theme,
    (v) => {
      localStorage.setItem(STORAGE_KEYS.theme, v)
    },
    { immediate: true },
  )
  watch(
    skin,
    (v) => {
      document.documentElement.setAttribute('data-skin', v)
      localStorage.setItem(STORAGE_KEYS.skin, v)
    },
    { immediate: true },
  )

  watch(
    accentIndex,
    (v) => {
      applyAccentVars(document.documentElement, v)
      localStorage.setItem(STORAGE_KEYS.accent, String(v))
    },
    { immediate: true },
  )

  window.addEventListener('storage', (e) => {
    if (e.key === STORAGE_KEYS.theme && e.newValue && e.newValue !== theme.value) {
      theme.value = e.newValue as Theme
    }
    if (e.key === STORAGE_KEYS.accent && e.newValue != null) {
      const i = normalizeAccentIndex(Number(e.newValue))
      if (i !== accentIndex.value) accentIndex.value = i
    }
    if (e.key === STORAGE_KEYS.skin && e.newValue) {
      const next: Skin = e.newValue === 'spark' ? 'spark' : 'classic'
      if (next !== skin.value) skin.value = next
    }
  })

  function toggleTheme(): void {
    theme.value = theme.value === 'dark' ? 'light' : 'dark'
  }
  function cycleAccent(): void {
    accentIndex.value = (accentIndex.value + 1) % ACCENT_PALETTE.length
  }
  function setAccent(i: number): void {
    accentIndex.value = normalizeAccentIndex(i)
  }
  function toggleSkin(): void {
    skin.value = skin.value === 'spark' ? 'classic' : 'spark'
  }
  function setSkin(s: Skin): void {
    skin.value = s
  }
  function markSynced(ts: number = Date.now()): void {
    lastSyncTs.value = ts
  }

  const refreshListeners = new Set<() => void>()
  function onRefresh(fn: () => void): () => void {
    refreshListeners.add(fn)
    return () => refreshListeners.delete(fn)
  }
  function triggerRefresh(): void {
    refreshListeners.forEach((fn) => fn())
  }

  return {
    theme,
    accentIndex,
    accent,
    skin,
    effectiveTheme,
    lastSyncTs,
    user,
    toggleTheme,
    cycleAccent,
    setAccent,
    toggleSkin,
    setSkin,
    markSynced,
    onRefresh,
    triggerRefresh,
  }
})
