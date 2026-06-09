import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import { nextTick } from 'vue'
import PromptDialog from '@/components/PromptDialog.vue'
import { usePrompt } from '@/composables/usePrompt'

const { state, prompt, answer } = usePrompt()

let wrapper: VueWrapper | null = null

function resetState() {
  if (state.resolve) answer(null)
  state.open = false
  state.title = undefined
  state.message = undefined
  state.placeholder = undefined
  state.okText = undefined
  state.cancelText = undefined
  state.danger = undefined
  state.password = undefined
  state.value = ''
  state.resolve = null
}

describe('PromptDialog', () => {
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

  it('renders nothing while closed', () => {
    wrapper = mount(PromptDialog, { attachTo: document.body })
    expect(wrapper.find('.modal-overlay').exists()).toBe(false)
  })

  it('renders title / message / input after prompt()', async () => {
    wrapper = mount(PromptDialog, { attachTo: document.body })
    void prompt({
      title: '设置口令',
      message: '用于 AES 加密',
      placeholder: '至少 6 位',
      password: true,
    })
    await nextTick()
    expect(document.querySelector('.modal h3')?.textContent).toBe('设置口令')
    expect(document.querySelector('.prompt-message')?.textContent).toBe('用于 AES 加密')
    const input = document.querySelector('.prompt-input') as HTMLInputElement
    expect(input).toBeTruthy()
    expect(input.type).toBe('password')
    expect(input.placeholder).toBe('至少 6 位')
  })

  it('input defaults to text type when password not set', async () => {
    wrapper = mount(PromptDialog, { attachTo: document.body })
    void prompt({ title: 'name?' })
    await nextTick()
    const input = document.querySelector('.prompt-input') as HTMLInputElement
    expect(input.type).toBe('text')
  })

  it('resolves with typed value when confirm clicked', async () => {
    wrapper = mount(PromptDialog, { attachTo: document.body })
    const p = prompt({ title: 'pw?' })
    await nextTick()
    const input = document.querySelector('.prompt-input') as HTMLInputElement
    input.value = 'hunter2'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await nextTick()
    const btns = document.querySelectorAll('.modal-footer button')
    ;(btns[1] as HTMLButtonElement).click()
    await expect(p).resolves.toBe('hunter2')
    expect(state.open).toBe(false)
  })

  it('resolves null when cancel clicked', async () => {
    wrapper = mount(PromptDialog, { attachTo: document.body })
    const p = prompt({ title: 'pw?' })
    await nextTick()
    const btns = document.querySelectorAll('.modal-footer button')
    ;(btns[0] as HTMLButtonElement).click()
    await expect(p).resolves.toBeNull()
  })

  it('resolves null when backdrop closes the dialog', async () => {
    wrapper = mount(PromptDialog, { attachTo: document.body })
    const p = prompt({ title: 'pw?' })
    await nextTick()
    const overlay = document.querySelector('.modal-overlay') as HTMLElement
    overlay.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await expect(p).resolves.toBeNull()
  })

  it('submits on Enter key in the input', async () => {
    wrapper = mount(PromptDialog, { attachTo: document.body })
    const p = prompt({ title: 'pw?' })
    await nextTick()
    const input = document.querySelector('.prompt-input') as HTMLInputElement
    input.value = 'via-enter'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await nextTick()
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await expect(p).resolves.toBe('via-enter')
  })
})
