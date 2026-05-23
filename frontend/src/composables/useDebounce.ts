// composables/useDebounce.ts —— Vue ref 防抖

import { customRef, type Ref } from 'vue'

export function useDebouncedRef<T>(initial: T, delay = 300): Ref<T> {
  let timer: number | undefined
  return customRef<T>((track, trigger) => {
    let value = initial
    return {
      get() {
        track()
        return value
      },
      set(v: T) {
        if (timer !== undefined) window.clearTimeout(timer)
        timer = window.setTimeout(() => {
          value = v
          trigger()
        }, delay)
      },
    }
  })
}
