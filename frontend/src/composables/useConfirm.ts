// composables/useConfirm.ts —— 通用确认对话框
// 使用：const ok = await useConfirm().confirm({ message: '...', danger: true })
// 两个按钮是两种做法、关掉又要什么都不做时用 choose()：点 × 或按 Esc 得到 'dismiss'，和点「取消」分开。

import { reactive } from 'vue'

export interface ConfirmOptions {
  title?: string
  message: string
  okText?: string
  cancelText?: string
  danger?: boolean
}

export type ConfirmChoice = 'ok' | 'cancel' | 'dismiss'

interface ConfirmState extends ConfirmOptions {
  open: boolean
  resolve: ((v: ConfirmChoice) => void) | null
}

const state = reactive<ConfirmState>({
  open: false,
  message: '',
  resolve: null,
})

export function useConfirm() {
  function choose(opts: ConfirmOptions): Promise<ConfirmChoice> {
    return new Promise<ConfirmChoice>((resolve) => {
      Object.assign(state, {
        title: undefined,
        okText: undefined,
        cancelText: undefined,
        danger: undefined,
        ...opts,
        open: true,
        resolve,
      })
    })
  }
  function confirm(opts: ConfirmOptions): Promise<boolean> {
    return choose(opts).then((choice) => choice === 'ok')
  }
  function settle(choice: ConfirmChoice): void {
    state.open = false
    state.resolve?.(choice)
    state.resolve = null
  }
  function answer(v: boolean): void {
    settle(v ? 'ok' : 'cancel')
  }
  /** 没点按钮就关掉（右上角 ×、Esc、点遮罩） */
  function dismiss(): void {
    settle('dismiss')
  }
  return { state, confirm, choose, answer, dismiss }
}
