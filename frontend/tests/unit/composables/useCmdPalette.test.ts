import { describe, it, expect, beforeEach } from 'vitest'
import { useCmdPalette } from '@/composables/useCmdPalette'

const palette = useCmdPalette()

function resetPalette() {
  // module-shared state；用 clearRoute 清路由级，手动重置 globalCmds
  palette.clearRoute()
  palette.state.globalCmds.splice(0, palette.state.globalCmds.length)
  palette.state.open = false
  palette.state.query = ''
}

describe('useCmdPalette', () => {
  beforeEach(resetPalette)

  it('starts closed with empty query', () => {
    expect(palette.state.open).toBe(false)
    expect(palette.state.query).toBe('')
    expect(palette.filtered.value).toEqual([])
  })

  it('open() resets query and shows panel', () => {
    palette.state.query = 'leftover'
    palette.open()
    expect(palette.state.open).toBe(true)
    expect(palette.state.query).toBe('')
  })

  it('toggle() flips state', () => {
    palette.toggle()
    expect(palette.state.open).toBe(true)
    palette.toggle()
    expect(palette.state.open).toBe(false)
  })

  it('registerGlobal returns unregister function', () => {
    const unregister = palette.registerGlobal([
      { id: 'a', title: 'Action A', action: () => {} },
      { id: 'b', title: 'Action B', action: () => {} },
    ])
    expect(palette.filtered.value).toHaveLength(2)
    unregister()
    expect(palette.filtered.value).toHaveLength(0)
  })

  it('registerRoute + clearRoute', () => {
    palette.registerRoute([{ id: 'r1', title: 'Route 1', action: () => {} }])
    expect(palette.filtered.value).toHaveLength(1)
    palette.clearRoute()
    expect(palette.filtered.value).toHaveLength(0)
  })

  it('filtered by query against title and hint', () => {
    palette.registerGlobal([
      { id: 'a', title: 'Dashboard', hint: '总览', action: () => {} },
      { id: 'b', title: 'Config', hint: 'settings', action: () => {} },
    ])
    palette.state.query = 'dash'
    expect(palette.filtered.value.map((c) => c.id)).toEqual(['a'])

    palette.state.query = 'settings'
    expect(palette.filtered.value.map((c) => c.id)).toEqual(['b'])

    palette.state.query = ''
    expect(palette.filtered.value).toHaveLength(2)
  })

  it('execute closes panel and invokes action', async () => {
    let called = false
    const cmd = {
      id: 'x',
      title: 'X',
      action: () => {
        called = true
      },
    }
    palette.open()
    await palette.execute(cmd)
    expect(called).toBe(true)
    expect(palette.state.open).toBe(false)
  })
})
