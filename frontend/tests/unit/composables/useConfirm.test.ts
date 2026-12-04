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

  it('clears optional labels and styling omitted by the next dialog', async () => {
    const { confirm, answer, state } = useConfirm()
    const first = confirm({
      title: '导出含明文密钥？',
      message: '选择导出方式',
      okText: '含密钥导出',
      cancelText: '仅脱敏导出',
      danger: true,
    })
    answer(false)
    await first

    const second = confirm({ message: '确认导入？' })

    expect(state.title).toBeUndefined()
    expect(state.okText).toBeUndefined()
    expect(state.cancelText).toBeUndefined()
    expect(state.danger).toBeUndefined()

    answer(false)
    await second
  })

  it('choose() 分得清点了确认、点了取消和直接关掉', async () => {
    const { choose, answer, dismiss } = useConfirm()
    const ok = choose({ message: 'a' })
    answer(true)
    await expect(ok).resolves.toBe('ok')
    const cancel = choose({ message: 'b' })
    answer(false)
    await expect(cancel).resolves.toBe('cancel')
    const closed = choose({ message: 'c' })
    dismiss()
    await expect(closed).resolves.toBe('dismiss')
  })

  it('confirm() 被直接关掉时按取消算', async () => {
    const { confirm, dismiss } = useConfirm()
    const promise = confirm({ message: 'd' })
    dismiss()
    await expect(promise).resolves.toBe(false)
  })
})
