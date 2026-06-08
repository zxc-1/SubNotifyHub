import { describe, it, expect, beforeEach } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { nextTick } from 'vue'
import CmdPalette from '@/components/CmdPalette.vue'
import { useCmdPalette } from '@/composables/useCmdPalette'

const palette = useCmdPalette()

function reset() {
  palette.clearRoute()
  palette.state.globalCmds.splice(0, palette.state.globalCmds.length)
  palette.state.open = false
  palette.state.query = ''
  document.body.innerHTML = ''
}

describe('CmdPalette', () => {
  beforeEach(reset)

  it('renders nothing when closed', () => {
    mount(CmdPalette, { attachTo: document.body })
    expect(document.querySelector('.cmd-overlay')).toBeNull()
  })

  it('shows panel + commands when opened', async () => {
    mount(CmdPalette, { attachTo: document.body })
    palette.registerGlobal([
      { id: 'a', title: 'Action A', hint: 'doit', action: () => {} },
      { id: 'b', title: 'Action B', action: () => {} },
    ])
    palette.open()
    await nextTick()
    const items = document.querySelectorAll('.cmd-item')
    expect(items.length).toBe(2)
    expect(items[0]?.textContent).toContain('Action A')
  })

  it('filters by query against title and hint', async () => {
    mount(CmdPalette, { attachTo: document.body })
    palette.registerGlobal([
      { id: 'a', title: 'Dashboard', hint: '总览', action: () => {} },
      { id: 'b', title: 'Config', hint: 'settings', action: () => {} },
    ])
    palette.open()
    await nextTick()
    palette.state.query = 'config'
    await nextTick()
    const items = document.querySelectorAll('.cmd-item')
    expect(items.length).toBe(1)
    expect(items[0]?.textContent).toContain('Config')
  })

  it('shows empty hint when query matches nothing', async () => {
    mount(CmdPalette, { attachTo: document.body })
    palette.registerGlobal([{ id: 'a', title: 'Dashboard', action: () => {} }])
    palette.open()
    await nextTick()
    palette.state.query = 'xyz-nonexistent'
    await nextTick()
    expect(document.querySelector('.cmd-empty')?.textContent).toContain('未找到')
  })

  it('ArrowDown / ArrowUp cycle activeIndex and Enter executes', async () => {
    mount(CmdPalette, { attachTo: document.body })
    let triggered = ''
    palette.registerGlobal([
      {
        id: 'a',
        title: 'A',
        action: () => {
          triggered = 'a'
        },
      },
      {
        id: 'b',
        title: 'B',
        action: () => {
          triggered = 'b'
        },
      },
      {
        id: 'c',
        title: 'C',
        action: () => {
          triggered = 'c'
        },
      },
    ])
    palette.open()
    await nextTick()
    const input = document.querySelector('.cmd-input-wrap input') as HTMLInputElement
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    await nextTick()
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    await nextTick()
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await flushPromises()
    expect(triggered).toBe('c')
    expect(palette.state.open).toBe(false)
  })

  it('clicking a cmd-item executes and closes', async () => {
    mount(CmdPalette, { attachTo: document.body })
    let triggered = false
    palette.registerGlobal([
      {
        id: 'a',
        title: 'A',
        action: () => {
          triggered = true
        },
      },
    ])
    palette.open()
    await nextTick()
    const item = document.querySelector('.cmd-item') as HTMLButtonElement
    item.click()
    await flushPromises()
    expect(triggered).toBe(true)
    expect(palette.state.open).toBe(false)
  })

  it('clicking backdrop closes the palette', async () => {
    mount(CmdPalette, { attachTo: document.body })
    palette.open()
    await nextTick()
    const overlay = document.querySelector('.cmd-overlay') as HTMLElement
    overlay.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await nextTick()
    expect(palette.state.open).toBe(false)
  })
})
