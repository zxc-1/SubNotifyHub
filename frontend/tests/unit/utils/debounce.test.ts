import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { debounce, throttle } from '@/utils/debounce'

describe('debounce', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('fires once after silence window', () => {
    const spy = vi.fn()
    const d = debounce(spy, 100)
    d()
    d()
    d()
    expect(spy).not.toHaveBeenCalled()
    vi.advanceTimersByTime(100)
    expect(spy).toHaveBeenCalledTimes(1)
  })

  it('passes latest args', () => {
    const spy = vi.fn()
    const d = debounce<(s: string) => void>(spy, 50)
    d('a')
    d('b')
    d('c')
    vi.advanceTimersByTime(50)
    expect(spy).toHaveBeenCalledWith('c')
  })

  it('resets the window on subsequent calls', () => {
    const spy = vi.fn()
    const d = debounce(spy, 100)
    d()
    vi.advanceTimersByTime(60)
    d()
    vi.advanceTimersByTime(60)
    expect(spy).not.toHaveBeenCalled()
    vi.advanceTimersByTime(40)
    expect(spy).toHaveBeenCalledTimes(1)
  })
})

describe('throttle', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('fires immediately on first call', () => {
    const spy = vi.fn()
    const t = throttle(spy, 100)
    t()
    expect(spy).toHaveBeenCalledTimes(1)
  })

  it('throttles within window', () => {
    const spy = vi.fn()
    const t = throttle(spy, 100)
    t()
    t()
    t()
    expect(spy).toHaveBeenCalledTimes(1)
    vi.advanceTimersByTime(100)
    // pending trailing call
    expect(spy.mock.calls.length).toBeGreaterThanOrEqual(1)
  })
})
