// composables/useLocalStorage.ts —— 简洁的 localStorage ref
// 注：如已引入 @vueuse/core 可直接用其 useStorage；本封装保留是为了 0 依赖兜底。

import { ref, watch, type Ref } from 'vue'

export function useLocalStorage<T>(key: string, defaultValue: T): Ref<T> {
  const raw = localStorage.getItem(key)
  let initial = defaultValue
  if (raw !== null) {
    try {
      initial = JSON.parse(raw) as T
    } catch {
      initial = raw as unknown as T
    }
  }
  const r = ref(initial) as Ref<T>

  watch(
    r,
    (v) => {
      try {
        localStorage.setItem(key, JSON.stringify(v))
      } catch {
        /* quota or private mode */
      }
    },
    { deep: true },
  )

  window.addEventListener('storage', (e) => {
    if (e.key !== key || e.newValue === null) return
    try {
      r.value = JSON.parse(e.newValue) as T
    } catch {
      r.value = e.newValue as unknown as T
    }
  })

  return r
}
