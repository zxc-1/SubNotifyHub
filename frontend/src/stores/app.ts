// stores/app.ts —— 全局应用状态：主题、accent、sync、全局刷新事件

import { defineStore } from 'pinia'
import { ref, computed, watch } from 'vue'
import {
  ACCENT_PALETTE,
  applyAccentVars,
  normalizeAccentIndex,
  STORAGE_KEYS,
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

  const theme = ref<Theme>(initialTheme)
  const accentIndex = ref<number>(initialAccent)
  const lastSyncTs = ref<number>(Date.now())
  const user = ref(window.__APP_CONFIG__?.user ?? null)

  const accent = computed(() => ACCENT_PALETTE[accentIndex.value])

  watch(
    theme,
    (v) => {
      document.documentElement.setAttribute('data-theme', v)
      localStorage.setItem(STORAGE_KEYS.theme, v)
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
    lastSyncTs,
    user,
    toggleTheme,
    cycleAccent,
    setAccent,
    markSynced,
    onRefresh,
    triggerRefresh,
  }
})
