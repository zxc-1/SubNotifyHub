import { describe, it, expect, beforeEach, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import ToastStack from '@/components/ToastStack.vue'
import { useToast } from '@/composables/useToast'

const toast = useToast()

function reset() {
  // 清空全局 toast 队列与残留 Teleport 节点
  toast.items.splice(0, toast.items.length)
  document.body.innerHTML = ''
}

describe('ToastStack', () => {
  beforeEach(reset)

  it('renders a toast message', async () => {
    mount(ToastStack, { attachTo: document.body })
    toast.info('hello world')
    await nextTick()
    expect(document.querySelector('.toast-message')?.textContent).toContain('hello world')
  })

  it('action button 点击会触发 onClick 并 dismiss 该 toast', async () => {
    mount(ToastStack, { attachTo: document.body })
    const onClick = vi.fn()
    toast.info('with action', { action: { label: '撤销', onClick }, duration: 0 })
    await nextTick()

    expect(toast.items.length).toBe(1)
    const actionBtn = document.querySelector<HTMLButtonElement>('.toast-action')
    expect(actionBtn).not.toBeNull()
    expect(actionBtn?.textContent).toContain('撤销')

    actionBtn?.click()
    await nextTick()

    // 两个行为都要保住：用户回调被调用 + toast 被移除
    expect(onClick).toHaveBeenCalledTimes(1)
    expect(toast.items.length).toBe(0)
  })

  it('close button 点击只 dismiss 不触发 action', async () => {
    mount(ToastStack, { attachTo: document.body })
    const onClick = vi.fn()
    toast.info('closable', { action: { label: '撤销', onClick }, duration: 0 })
    await nextTick()

    document.querySelector<HTMLButtonElement>('.toast-close')?.click()
    await nextTick()

    expect(onClick).not.toHaveBeenCalled()
    expect(toast.items.length).toBe(0)
  })
})
