// composables/useModal.ts —— modal 注册/打开/关闭
// App.vue 内挂载所有当前打开的 modal；调用方传入 component + props

import { reactive, markRaw, type Component } from 'vue'

export interface ModalInstance {
  id: number
  component: Component
  props: Record<string, unknown>
  resolve: (value: unknown) => void
}

const state = reactive<{ stack: ModalInstance[] }>({ stack: [] })
let seq = 0

export function useModal() {
  function open<T = unknown>(
    component: Component,
    props: Record<string, unknown> = {},
  ): Promise<T> {
    return new Promise<T>((resolve) => {
      state.stack.push({
        id: ++seq,
        component: markRaw(component),
        props,
        resolve: resolve as (v: unknown) => void,
      })
    })
  }
  function close(id: number, value: unknown = undefined): void {
    const i = state.stack.findIndex((m) => m.id === id)
    if (i < 0) return
    const m = state.stack[i]
    state.stack.splice(i, 1)
    m.resolve(value)
  }
  function closeAll(): void {
    while (state.stack.length) close(state.stack[state.stack.length - 1].id)
  }
  return { stack: state.stack, open, close, closeAll }
}
