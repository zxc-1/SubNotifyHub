// composables/useTheme.ts —— 主题与强调色访问门面（薄包装 app store）

import { storeToRefs } from 'pinia'
import { useAppStore } from '@/stores/app'

export function useTheme() {
  const store = useAppStore()
  const { theme, accent, accentIndex, skin, effectiveTheme } = storeToRefs(store)
  return {
    theme,
    accent,
    accentIndex,
    skin,
    effectiveTheme,
    toggleTheme: store.toggleTheme,
    cycleAccent: store.cycleAccent,
    setAccent: store.setAccent,
    toggleSkin: store.toggleSkin,
    setSkin: store.setSkin,
  }
}
