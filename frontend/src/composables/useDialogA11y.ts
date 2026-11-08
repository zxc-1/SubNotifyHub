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

type StyleSnapshot = Record<string, { value: string; priority: string }>
interface ScrollLockSnapshot {
  left: number
  top: number
  body: StyleSnapshot
  html: StyleSnapshot
}

const BODY_LOCK_PROPERTIES = ['position', 'top', 'left', 'right', 'width', 'height', 'overflow'] as const
const HTML_LOCK_PROPERTIES = ['overflow'] as const
let scrollLockDepth = 0
let scrollLockSnapshot: ScrollLockSnapshot | null = null

function captureStyles(element: HTMLElement, properties: readonly string[]): StyleSnapshot {
  const snapshot: StyleSnapshot = {}
  for (const property of properties) {
    snapshot[property] = {
      value: element.style.getPropertyValue(property),
      priority: element.style.getPropertyPriority(property),
    }
  }
  return snapshot
}

function restoreStyles(element: HTMLElement, snapshot: StyleSnapshot): void {
  for (const [property, value] of Object.entries(snapshot)) {
    if (value.value) element.style.setProperty(property, value.value, value.priority)
    else element.style.removeProperty(property)
  }
}

function currentScrollPosition(): { left: number; top: number } {
  const root = document.scrollingElement
  return {
    left: Number(window.scrollX ?? root?.scrollLeft ?? 0),
    top: Number(window.scrollY ?? root?.scrollTop ?? 0),
  }
}

/**
 * Lock the document without changing the active scroll root.  Toggling
 * html/body overflow directly can make Chromium select a new root and jump
 * the poster wall; a fixed body keeps the exact pixels under the overlay.
 */
function acquireScrollLock(): ScrollLockSnapshot {
  const existing = scrollLockSnapshot
  if (scrollLockDepth > 0 && existing) {
    scrollLockDepth += 1
    return existing
  }

  const position = currentScrollPosition()
  const body = document.body
  const html = document.documentElement
  const snapshot: ScrollLockSnapshot = {
    ...position,
    body: captureStyles(body, BODY_LOCK_PROPERTIES),
    html: captureStyles(html, HTML_LOCK_PROPERTIES),
  }
  scrollLockSnapshot = snapshot
  scrollLockDepth = 1

  body.style.setProperty('position', 'fixed')
  body.style.setProperty('top', `-${position.top}px`)
  body.style.setProperty('left', `-${position.left}px`)
  body.style.setProperty('right', '0')
  body.style.setProperty('width', '100%')
  // The global `html, body { height: 100% }` would cap the fixed body at one
  // viewport; shifted up by scrollY, its overflow:hidden then clips the page
  // under the overlay to blank.  Let the box grow with its content instead.
  body.style.setProperty('height', 'auto')
  body.style.setProperty('overflow', 'hidden')
  // Keep html as the scroll root.  Setting html overflow here makes Chromium
  // reset scrollY before the fixed body can preserve the background pixels.
  document.documentElement.classList.add('modal-open')
  document.body.classList.add('modal-open')
  return snapshot
}

function releaseScrollLock(): void {
  if (scrollLockDepth <= 0) return
  scrollLockDepth -= 1
  if (scrollLockDepth > 0 || !scrollLockSnapshot) return

  const snapshot = scrollLockSnapshot
  scrollLockSnapshot = null
  restoreStyles(document.body, snapshot.body)
  restoreStyles(document.documentElement, snapshot.html)
  document.documentElement.classList.remove('modal-open')
  document.body.classList.remove('modal-open')
  const current = currentScrollPosition()
  if (current.left !== snapshot.left || current.top !== snapshot.top) {
    try {
      window.scrollTo({ left: snapshot.left, top: snapshot.top, behavior: 'auto' })
    } catch {
      window.scrollTo(snapshot.left, snapshot.top)
    }
    const root = document.scrollingElement
    if (root) {
      root.scrollLeft = snapshot.left
      root.scrollTop = snapshot.top
    }
  }
}

function focusableWithin(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (el) => el.offsetParent !== null || el === document.activeElement,
  )
}

export function useDialogA11y(opts: DialogA11yOptions): void {
  const lockScroll = opts.lockScroll !== false
  let previouslyFocused: HTMLElement | null = null
  let instanceLocked = false

  function focusWithoutScroll(el: HTMLElement): void {
    try {
      el.focus({ preventScroll: true })
    } catch {
      el.focus()
    }
  }

  function restoreFocus(): void {
    if (previouslyFocused?.isConnected) focusWithoutScroll(previouslyFocused)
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
        if (open && !instanceLocked) {
          acquireScrollLock()
          instanceLocked = true
        } else if (!open && instanceLocked) {
          instanceLocked = false
          releaseScrollLock()
        }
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
          focusWithoutScroll(items[0] ?? root)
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
    if (lockScroll && instanceLocked) {
      instanceLocked = false
      releaseScrollLock()
    }
    restoreFocus()
  })
}
