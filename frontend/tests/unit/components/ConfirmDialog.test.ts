import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import { useConfirm } from '@/composables/useConfirm'

const { state, confirm, answer, choose } = useConfirm()

let wrapper: VueWrapper | null = null

function resetState() {
  if (state.resolve) {
    // 排空任何上轮测试遗留的 pending promise
    answer(false)
  }
  state.open = false
  state.title = undefined
  state.message = ''
  state.okText = undefined
  state.cancelText = undefined
  state.danger = undefined
  state.resolve = null
}

describe('ConfirmDialog', () => {
  beforeEach(() => {
    resetState()
  })

  afterEach(() => {
    resetState()
    if (wrapper) {
      wrapper.unmount()
      wrapper = null
    }
  })

  it('点右上角 × 关掉时，choose() 得到 dismiss 而不是 cancel', async () => {
    wrapper = mount(ConfirmDialog, { attachTo: document.body })
    const result = choose({ message: '三选一', cancelText: '另一种做法' })
    await nextTick()
    ;(
      document.querySelector('.modal-header button[aria-label="关闭"]') as HTMLButtonElement
    ).click()
    await expect(result).resolves.toBe('dismiss')
  })

  it('renders nothing while closed', () => {
    wrapper = mount(ConfirmDialog, { attachTo: document.body })
    expect(wrapper.find('.modal-overlay').exists()).toBe(false)
  })

  it('renders message + custom labels after confirm()', async () => {
    wrapper = mount(ConfirmDialog, { attachTo: document.body })
    void confirm({
      title: '删除？',
      message: '这一步无法撤销',
      okText: '删了吧',
      cancelText: '算了',
    })
    await nextTick()
    expect(document.querySelector('.modal h3')?.textContent).toBe('删除？')
    expect(document.querySelector('.confirm-message')?.textContent).toBe('这一步无法撤销')
    const btns = document.querySelectorAll('.modal-footer button')
    expect(btns[0]?.textContent?.trim()).toBe('算了')
    expect(btns[1]?.textContent?.trim()).toBe('删了吧')
  })

  it('falls back to default labels and title when not provided', async () => {
    wrapper = mount(ConfirmDialog, { attachTo: document.body })
    void confirm({ message: 'plain message' })
    await nextTick()
    expect(document.querySelector('.modal h3')?.textContent).toBe('请确认')
    const btns = document.querySelectorAll('.modal-footer button')
    expect(btns[0]?.textContent?.trim()).toBe('取消')
    expect(btns[1]?.textContent?.trim()).toBe('确认')
  })

  it('resolves true when confirm button clicked', async () => {
    wrapper = mount(ConfirmDialog, { attachTo: document.body })
    const p = confirm({ message: 'ok?' })
    await nextTick()
    const btns = document.querySelectorAll('.modal-footer button')
    ;(btns[1] as HTMLButtonElement).click()
    await expect(p).resolves.toBe(true)
    expect(state.open).toBe(false)
  })

  it('resolves false when cancel button clicked', async () => {
    wrapper = mount(ConfirmDialog, { attachTo: document.body })
    const p = confirm({ message: 'ok?' })
    await nextTick()
    const btns = document.querySelectorAll('.modal-footer button')
    ;(btns[0] as HTMLButtonElement).click()
    await expect(p).resolves.toBe(false)
    expect(state.open).toBe(false)
  })

  it('resolves false when modal backdrop closes the dialog', async () => {
    wrapper = mount(ConfirmDialog, { attachTo: document.body })
    const p = confirm({ message: 'ok?' })
    await nextTick()
    const overlay = document.querySelector('.modal-overlay') as HTMLElement
    overlay.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await expect(p).resolves.toBe(false)
  })

  it('applies danger styling to the confirm button when danger=true', async () => {
    wrapper = mount(ConfirmDialog, { attachTo: document.body })
    void confirm({ message: 'destroy?', danger: true, okText: '删除' })
    await nextTick()
    const confirmBtn = document.querySelectorAll('.modal-footer button')[1] as HTMLElement
    expect(confirmBtn.textContent?.trim()).toBe('删除')
    expect(confirmBtn.className).toMatch(/danger/)
  })
})
