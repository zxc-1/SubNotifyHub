// composables/useConfirm.ts —— 通用确认对话框
// 使用：const ok = await useConfirm().confirm({ message: '...', danger: true })

import { reactive } from 'vue'

export interface ConfirmOptions {
  title?: string
  message: string
  okText?: string
  cancelText?: string
  danger?: boolean
}

interface ConfirmState extends ConfirmOptions {
  open: boolean
  resolve: ((v: boolean) => void) | null
}

const state = reactive<ConfirmState>({
  open: false,
  message: '',
  resolve: null,
})

export function useConfirm() {
  function confirm(opts: ConfirmOptions): Promise<boolean> {
    return new Promise<boolean>((resolve) => {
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
  function answer(v: boolean): void {
    state.open = false
    state.resolve?.(v)
    state.resolve = null
  }
  return { state, confirm, answer }
}
