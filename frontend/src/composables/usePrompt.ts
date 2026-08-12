// composables/usePrompt.ts —— 通用文本/口令输入对话框
// 使用：const pw = await usePrompt().prompt({ title: '输入口令', password: true })
//       resolve string=已输入值；resolve null=用户取消。

import { reactive } from 'vue'

export interface PromptOptions {
  title?: string
  message?: string
  placeholder?: string
  okText?: string
  cancelText?: string
  danger?: boolean
  /** true 时输入框为 password 类型 */
  password?: boolean
  /** 预填初始值 */
  defaultValue?: string
}

interface PromptState extends PromptOptions {
  open: boolean
  value: string
  resolve: ((v: string | null) => void) | null
}

const state = reactive<PromptState>({
  open: false,
  value: '',
  resolve: null,
})

export function usePrompt() {
  function prompt(opts: PromptOptions): Promise<string | null> {
    return new Promise<string | null>((resolve) => {
      Object.assign(state, {
        title: undefined,
        message: undefined,
        placeholder: undefined,
        okText: undefined,
        cancelText: undefined,
        danger: undefined,
        password: undefined,
        defaultValue: undefined,
        ...opts,
        value: opts.defaultValue ?? '',
        open: true,
        resolve,
      })
    })
  }
  function answer(v: string | null): void {
    state.open = false
    state.resolve?.(v)
    state.resolve = null
  }
  return { state, prompt, answer }
}
