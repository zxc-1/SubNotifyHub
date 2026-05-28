// composables/useKeyboard.ts —— 全局快捷键
// 默认绑定：⌘K / Ctrl+K → cmdPalette.toggle()；Esc → 关闭顶层（cmdPalette / confirm / modal stack）

import { onMounted, onBeforeUnmount } from 'vue'
import { useCmdPalette } from './useCmdPalette'
import { useConfirm } from './useConfirm'
import { useModal } from './useModal'

export function useGlobalKeyboard(): void {
  const cmd = useCmdPalette()
  const confirmCtx = useConfirm()
  const modal = useModal()

  function onKey(e: KeyboardEvent): void {
    const target = e.target as HTMLElement | null
    const isEditable =
      target?.tagName === 'INPUT' ||
      target?.tagName === 'TEXTAREA' ||
      target?.isContentEditable === true

    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault()
      cmd.toggle()
      return
    }
    if (e.key === 'Escape') {
      if (modal.stack.length) {
        modal.close(modal.stack[modal.stack.length - 1].id)
        return
      }
      if (confirmCtx.state.open) {
        confirmCtx.answer(false)
        return
      }
      if (cmd.state.open) {
        cmd.close()
        return
      }
    }
    if (e.key === '/' && !isEditable && !cmd.state.open) {
      e.preventDefault()
      cmd.open()
    }
  }

  onMounted(() => window.addEventListener('keydown', onKey))
  onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
}
