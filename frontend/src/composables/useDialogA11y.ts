// composables/useDialogA11y.ts —— 为手写弹窗/抽屉补齐可访问性行为
// 统一提供：Escape 关闭、打开时聚焦、关闭恢复焦点、Tab 焦点陷阱、body 滚动锁
//
// 用法（在 <script setup> 内）：
//   const dialogRef = ref<HTMLElement | null>(null)
//   useDialogA11y({
//     isOpen: () => props.open,
//     container: dialogRef,
//     onClose: () => emit('close'),
//   })
// 模板里把 ref 绑到对话框根元素，并加 tabindex="-1"：
//   <div ref="dialogRef" role="dialog" aria-modal="true" tabindex="-1"> … </div>
//
// 设计要点：
// - 焦点陷阱比共享 Modal.vue 更强（共享版仅初始聚焦，未捕获 Tab 循环）。
// - 监听挂在 document 上（捕获阶段），兼容 Teleport 到 body 之外的弹窗。
// - dismissible=false 时不响应 Escape，与共享 Modal.vue 语义一致。

import { nextTick, onBeforeUnmount, watch, type Ref } from 'vue'

export interface DialogA11yOptions {
  /** 返回当前是否打开（响应式 getter） */
  isOpen: () => boolean
  /** 对话框根元素（焦点陷阱与初始聚焦的边界） */
  container: Ref<HTMLElement | null>
  /** 请求关闭时回调（通常 emit('close')） */
  onClose: () => void
  /** 是否允许 Escape 关闭，默认 true */
  dismissible?: () => boolean
  /** 是否锁定 body 滚动，默认 true */
  lockScroll?: boolean
}

const FOCUSABLE =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'

function focusableWithin(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (el) => el.offsetParent !== null || el === document.activeElement,
  )
}

export function useDialogA11y(opts: DialogA11yOptions): void {
  const lockScroll = opts.lockScroll !== false
  let previouslyFocused: HTMLElement | null = null

  function restoreFocus(): void {
    if (previouslyFocused?.isConnected) previouslyFocused.focus()
    previouslyFocused = null
  }

  function onKeydown(e: KeyboardEvent): void {
    if (!opts.isOpen()) return
    const root = opts.container.value
    if (!root) return

    if (e.key === 'Escape') {
      if (opts.dismissible && !opts.dismissible()) return
      e.stopPropagation()
      e.preventDefault()
      opts.onClose()
      return
    }

    if (e.key !== 'Tab') return
    // Tab 焦点陷阱：在对话框内循环
    const items = focusableWithin(root)
    if (!items.length) {
      e.preventDefault()
      root.focus()
      return
    }
    const first = items[0]
    const last = items[items.length - 1]
    const active = document.activeElement as HTMLElement | null
    const inside = root.contains(active)
    if (e.shiftKey) {
      if (!inside || active === first || active === root) {
        e.preventDefault()
        last.focus()
      }
    } else if (!inside || active === last) {
      e.preventDefault()
      first.focus()
    }
  }

  watch(
    () => opts.isOpen(),
    async (open) => {
      if (typeof document === 'undefined') return
      if (lockScroll) {
        document.documentElement.classList.toggle('modal-open', open)
        document.body.classList.toggle('modal-open', open)
      }
      if (open) {
        previouslyFocused =
          document.activeElement instanceof HTMLElement ? document.activeElement : null
        await nextTick()
        // 聚焦首个可聚焦元素。部分弹窗用 visibility 过渡（带延迟）切换，过渡期间
        // focus() 静默失败；故用基于定时器的有界重试（每 40ms，最多 ~600ms），命中即停。
        // 用 setTimeout 而非 rAF：headless/后台标签页会节流 rAF，定时器更可靠。
        let tries = 0
        const focusFirst = (): void => {
          const root = opts.container.value
          if (!root || !opts.isOpen()) return
          if (typeof document === 'undefined') return
          if (root.contains(document.activeElement)) return
          const items = focusableWithin(root)
          ;(items[0] ?? root).focus()
          if (!root.contains(document.activeElement) && tries++ < 15) {
            setTimeout(focusFirst, 40)
          }
        }
        focusFirst()
        return
      }
      restoreFocus()
    },
    { immediate: true },
  )

  if (typeof document !== 'undefined') {
    document.addEventListener('keydown', onKeydown, true)
  }

  onBeforeUnmount(() => {
    if (typeof document === 'undefined') return
    document.removeEventListener('keydown', onKeydown, true)
    if (lockScroll) {
      document.documentElement.classList.remove('modal-open')
      document.body.classList.remove('modal-open')
    }
    restoreFocus()
  })
}
