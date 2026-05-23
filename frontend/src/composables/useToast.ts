// composables/useToast.ts —— 全局 toast 队列
// 使用方式：在 App.vue 内挂一个 <ToastStack />；任何地方调 useToast().success(...)

import { reactive } from 'vue'

export type ToastType = 'info' | 'success' | 'warn' | 'error'

export interface ToastItem {
  id: number
  type: ToastType
  message: string
  duration: number
  action?: { label: string; onClick: () => void }
}

export interface ToastOptions {
  duration?: number
  action?: ToastItem['action']
}

const state = reactive<{ items: ToastItem[] }>({ items: [] })
let seq = 0

function push(type: ToastType, message: string, opts?: ToastOptions): number {
  const id = ++seq
  const duration = opts?.duration ?? (type === 'error' ? 5000 : 3000)
  state.items.push({ id, type, message, duration, action: opts?.action })
  if (duration > 0) window.setTimeout(() => dismiss(id), duration)
  return id
}

function dismiss(id: number): void {
  const i = state.items.findIndex((t) => t.id === id)
  if (i >= 0) state.items.splice(i, 1)
}

export function useToast() {
  return {
    items: state.items,
    info: (msg: string, opts?: ToastOptions) => push('info', msg, opts),
    success: (msg: string, opts?: ToastOptions) => push('success', msg, opts),
    warn: (msg: string, opts?: ToastOptions) => push('warn', msg, opts),
    error: (msg: string, opts?: ToastOptions) => push('error', msg, opts),
    dismiss,
  }
}
