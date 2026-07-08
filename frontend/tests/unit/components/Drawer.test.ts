import { describe, it, expect, beforeEach } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import Drawer from '@/components/Drawer.vue'

const drawerSource = () => readFileSync(join(process.cwd(), 'src/components/Drawer.vue'), 'utf-8')

describe('Drawer', () => {
  beforeEach(() => {
    document.documentElement.className = ''
    document.body.className = ''
    document.body.innerHTML = ''
  })

  it('labels dialog, focuses it, and restores previous focus', async () => {
    const trigger = document.createElement('button')
    trigger.textContent = 'open'
    document.body.appendChild(trigger)
    trigger.focus()

    const wrapper = mount(Drawer, {
      props: { open: true, title: '详情' },
      attachTo: document.body,
    })
    await nextTick()

    const drawer = document.querySelector('.drawer') as HTMLElement
    const title = document.querySelector('.drawer h3') as HTMLElement
    expect(document.activeElement).toBe(drawer)
    expect(drawer.getAttribute('aria-labelledby')).toBe(title.id)
    expect(document.documentElement.classList.contains('modal-open')).toBe(true)
    expect(document.body.classList.contains('modal-open')).toBe(true)

    await wrapper.setProps({ open: false })
    await nextTick()
    expect(document.activeElement).toBe(trigger)
    expect(document.documentElement.classList.contains('modal-open')).toBe(false)
    expect(document.body.classList.contains('modal-open')).toBe(false)
  })

  it('pressing Escape emits close', async () => {
    const wrapper = mount(Drawer, {
      props: { open: true, title: '详情' },
      attachTo: document.body,
    })
    await nextTick()

    const drawer = document.querySelector('.drawer') as HTMLElement
    drawer.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))

    expect(wrapper.emitted('close')).toBeTruthy()
  })

  it('hides drawer body scrollbar without scoped html pseudo-element rules', () => {
    const source = drawerSource()

    expect(source).toMatch(/\.drawer-body\s*\{[^}]*scrollbar-width:\s*none/s)
    expect(source).toMatch(/\.drawer-body\s*\{[^}]*-ms-overflow-style:\s*none/s)
    expect(source).toMatch(/\.drawer-body::-webkit-scrollbar\s*\{[^}]*display:\s*none/s)
    expect(source).not.toContain(':global(html.modal-open)::-webkit-scrollbar')
    expect(source).not.toMatch(/html\.modal-open\s*\{[^}]*display:\s*none/s)
  })
})
