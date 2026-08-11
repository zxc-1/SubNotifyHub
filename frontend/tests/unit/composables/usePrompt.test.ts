import { describe, it, expect, beforeEach } from 'vitest'
import { usePrompt } from '@/composables/usePrompt'

describe('usePrompt', () => {
  beforeEach(() => {
    const { state, answer } = usePrompt()
    if (state.open) answer(null)
    state.title = undefined
    state.message = undefined
    state.placeholder = undefined
    state.okText = undefined
    state.cancelText = undefined
    state.danger = undefined
    state.password = undefined
  })

  it('prompt() opens dialog and resolves with answer(value)', async () => {
    const { prompt, answer, state } = usePrompt()
    const promise = prompt({ title: '输入口令' })
    expect(state.open).toBe(true)
    expect(state.title).toBe('输入口令')

    answer('secret-123')
    await expect(promise).resolves.toBe('secret-123')
    expect(state.open).toBe(false)
  })

  it('answer(null) resolves with null (cancelled)', async () => {
    const { prompt, answer } = usePrompt()
    const promise = prompt({ title: 'pw?' })
    answer(null)
    await expect(promise).resolves.toBeNull()
  })

  it('carries through message / placeholder / okText / cancelText / danger / password', () => {
    const { prompt, state } = usePrompt()
    void prompt({
      title: '设置口令',
      message: '用于加密',
      placeholder: '至少 6 位',
      okText: '确定',
      cancelText: '取消',
      danger: true,
      password: true,
    })
    expect(state.message).toBe('用于加密')
    expect(state.placeholder).toBe('至少 6 位')
    expect(state.okText).toBe('确定')
    expect(state.cancelText).toBe('取消')
    expect(state.danger).toBe(true)
    expect(state.password).toBe(true)
  })

  it('clears optional fields omitted by the next prompt', async () => {
    const { prompt, answer, state } = usePrompt()
    const first = prompt({
      title: '设置导出口令',
      message: '用于加密',
      placeholder: '输入口令',
      okText: '导出',
      cancelText: '取消导出',
      danger: true,
      password: true,
      defaultValue: 'secret',
    })
    answer(null)
    await first

    const second = prompt({ title: '输入名称' })

    expect(state.message).toBeUndefined()
    expect(state.placeholder).toBeUndefined()
    expect(state.okText).toBeUndefined()
    expect(state.cancelText).toBeUndefined()
    expect(state.danger).toBeUndefined()
    expect(state.password).toBeUndefined()
    expect(state.value).toBe('')

    answer(null)
    await second
  })
})
