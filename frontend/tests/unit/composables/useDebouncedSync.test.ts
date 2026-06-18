import { describe, it, expect, beforeEach, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { useDebouncedSync } from '@/composables/useDebouncedSync'

describe('useDebouncedSync', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  it('seeds the local model from the source getter', () => {
    const source = ref('hello')
    const { model } = useDebouncedSync(
      () => source.value,
      (v) => (source.value = v),
      300,
    )
    expect(model.value).toBe('hello')
  })

  it('does not write to source until the debounce delay elapses', async () => {
    const source = ref('')
    const setter = vi.fn((v: string) => (source.value = v))
    const { model } = useDebouncedSync(() => source.value, setter, 300)

    model.value = 'a'
    await nextTick()
    model.value = 'ab'
    await nextTick()
    model.value = 'abc'
    await nextTick()
    expect(setter).not.toHaveBeenCalled()

    vi.advanceTimersByTime(300)
    expect(setter).toHaveBeenCalledTimes(1)
    expect(setter).toHaveBeenLastCalledWith('abc')
  })

  it('flush() writes immediately and cancels the pending debounce', async () => {
    const source = ref('')
    const setter = vi.fn((v: string) => (source.value = v))
    const { model, flush } = useDebouncedSync(() => source.value, setter, 300)

    model.value = 'now'
    await nextTick()
    flush()
    expect(setter).toHaveBeenCalledTimes(1)
    expect(setter).toHaveBeenLastCalledWith('now')

    // 已 flush 后，挂起的定时器不应再触发第二次写入
    vi.advanceTimersByTime(300)
    expect(setter).toHaveBeenCalledTimes(1)
  })

  it('does not write when the value is unchanged from source', async () => {
    const source = ref('same')
    const setter = vi.fn((v: string) => (source.value = v))
    const { flush } = useDebouncedSync(() => source.value, setter, 300)
    flush()
    expect(setter).not.toHaveBeenCalled()
  })
})
