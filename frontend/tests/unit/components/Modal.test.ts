import { describe, it, expect, beforeEach } from 'vitest'
import { mount } from '@vue/test-utils'
import Modal from '@/components/Modal.vue'

describe('Modal', () => {
  beforeEach(() => {
    document.body.className = ''
    document.body.innerHTML = ''
  })

  it('does not render when open=false', () => {
    mount(Modal, { props: { open: false }, attachTo: document.body })
    expect(document.querySelector('.modal-overlay')).toBeNull()
    expect(document.body.classList.contains('modal-open')).toBe(false)
  })

  it('renders overlay + modal when open=true and toggles body class', async () => {
    mount(Modal, {
      props: { open: true, title: 'Demo' },
      slots: { default: '<p class="content">hi</p>' },
      attachTo: document.body,
    })
    expect(document.querySelector('.modal-overlay')).not.toBeNull()
    expect(document.querySelector('.modal h3')?.textContent).toBe('Demo')
    expect(document.querySelector('.content')?.textContent).toBe('hi')
    expect(document.body.classList.contains('modal-open')).toBe(true)
  })

  it('clicking close icon emits close', async () => {
    const wrapper = mount(Modal, {
      props: { open: true, title: 'Demo' },
      attachTo: document.body,
    })
    const closeBtn = document.querySelector('.modal-header button')
    expect(closeBtn).not.toBeNull()
    ;(closeBtn as HTMLElement).click()
    expect(wrapper.emitted('close')).toBeTruthy()
  })

  it('clicking backdrop emits close when dismissible', () => {
    const wrapper = mount(Modal, {
      props: { open: true, dismissible: true },
      attachTo: document.body,
    })
    const overlay = document.querySelector('.modal-overlay') as HTMLElement
    overlay.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    expect(wrapper.emitted('close')).toBeTruthy()
  })

  it('clicking backdrop does NOT emit close when dismissible=false', () => {
    const wrapper = mount(Modal, {
      props: { open: true, dismissible: false },
      attachTo: document.body,
    })
    const overlay = document.querySelector('.modal-overlay') as HTMLElement
    overlay.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    expect(wrapper.emitted('close')).toBeFalsy()
    // also: close icon should not render when not dismissible (no title either)
    expect(document.querySelector('.modal-header button')).toBeNull()
  })

  it('renders footer slot', () => {
    mount(Modal, {
      props: { open: true, title: 'Demo' },
      slots: { footer: '<button class="footer-btn">OK</button>' },
      attachTo: document.body,
    })
    expect(document.querySelector('.modal-footer .footer-btn')?.textContent).toBe('OK')
  })
})
