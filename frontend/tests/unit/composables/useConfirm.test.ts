import { describe, it, expect, beforeEach } from 'vitest'
import { useConfirm } from '@/composables/useConfirm'

describe('useConfirm', () => {
  beforeEach(() => {
    const { state, answer } = useConfirm()
    if (state.open) answer(false)
    state.title = undefined
    state.message = ''
    state.okText = undefined
    state.cancelText = undefined
    state.danger = undefined
  })

  it('confirm() opens dialog and resolves with answer(true)', async () => {
    const { confirm, answer, state } = useConfirm()
    const promise = confirm({ message: '继续？' })
    expect(state.open).toBe(true)
    expect(state.message).toBe('继续？')

    answer(true)
    await expect(promise).resolves.toBe(true)
    expect(state.open).toBe(false)
  })

  it('answer(false) resolves with false', async () => {
    const { confirm, answer } = useConfirm()
    const promise = confirm({ message: 'cancel?' })
    answer(false)
    await expect(promise).resolves.toBe(false)
  })

  it('carries through title / okText / cancelText / danger', () => {
    const { confirm, state } = useConfirm()
    confirm({
      title: '危险操作',
      message: '删除',
      okText: '删',
      cancelText: '不删',
      danger: true,
    })
    expect(state.title).toBe('危险操作')
    expect(state.okText).toBe('删')
    expect(state.cancelText).toBe('不删')
    expect(state.danger).toBe(true)
  })
})
