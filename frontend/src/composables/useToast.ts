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
// 每个 toast 的计时器句柄，供 hover 暂停 / 离开恢复使用
const timers = new Map<number, number>()

function clearTimer(id: number): void {
  const handle = timers.get(id)
  if (handle !== undefined) {
    window.clearTimeout(handle)
    timers.delete(id)
  }
}

function startTimer(id: number, duration: number): void {
  if (duration <= 0) return
  clearTimer(id)
  timers.set(
    id,
    window.setTimeout(() => dismiss(id), duration),
  )
}

function push(type: ToastType, message: string, opts?: ToastOptions): number {
  const id = ++seq
  const duration = opts?.duration ?? (type === 'error' ? 5000 : 3000)
  state.items.push({ id, type, message, duration, action: opts?.action })
  startTimer(id, duration)
  return id
}

function dismiss(id: number): void {
  clearTimer(id)
  const i = state.items.findIndex((t) => t.id === id)
  if (i >= 0) state.items.splice(i, 1)
}

// hover 进入：暂停自动消失，避免长消息没读完就消失
function pause(id: number): void {
  clearTimer(id)
}

// hover 离开：重新计时（重启完整时长）
function resume(id: number): void {
  const item = state.items.find((t) => t.id === id)
  if (item) startTimer(id, item.duration)
}

export function useToast() {
  return {
    items: state.items,
    info: (msg: string, opts?: ToastOptions) => push('info', msg, opts),
    success: (msg: string, opts?: ToastOptions) => push('success', msg, opts),
    warn: (msg: string, opts?: ToastOptions) => push('warn', msg, opts),
    error: (msg: string, opts?: ToastOptions) => push('error', msg, opts),
    dismiss,
    pause,
    resume,
  }
}
