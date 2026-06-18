// composables/useDebouncedSync.ts —— 把响应式来源（如 store filter）与一个本地输入 model 做防抖双向同步。
// 输入框绑定 model（即时回显，无延迟感），写回来源被防抖，避免每次击键触发昂贵的过滤 computed。

import { ref, watch, type Ref } from 'vue'

export interface DebouncedSync<T> {
  /** 绑定到 input v-model 的本地值（即时更新） */
  model: Ref<T>
  /** 立即写回来源并取消挂起的防抖（用于 Enter / blur / change） */
  flush: () => void
}

export function useDebouncedSync<T>(
  getSource: () => T,
  setSource: (v: T) => void,
  delay = 300,
): DebouncedSync<T> {
  const model = ref(getSource()) as Ref<T>
  let lastApplied = model.value
  let timer: number | undefined

  function apply(value: T): void {
    if (value === lastApplied) return
    lastApplied = value
    setSource(value)
  }

  function flush(): void {
    if (timer !== undefined) {
      window.clearTimeout(timer)
      timer = undefined
    }
    apply(model.value)
  }

  watch(model, (value) => {
    if (timer !== undefined) window.clearTimeout(timer)
    timer = window.setTimeout(() => {
      timer = undefined
      apply(value)
    }, delay)
  })

  // 来源被外部改动（如重置筛选）时，同步回本地 model
  watch(getSource, (value) => {
    if (value !== model.value) {
      lastApplied = value
      model.value = value
    }
  })

  return { model, flush }
}
