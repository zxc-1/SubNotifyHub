import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { effectScope, watch } from 'vue'
import { useDebouncedRef } from '@/composables/useDebounce'

describe('useDebouncedRef', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('exposes initial value synchronously', () => {
    const r = useDebouncedRef('init', 100)
    expect(r.value).toBe('init')
  })

  it('delays committing the new value until the silence window elapses', () => {
    const r = useDebouncedRef('a', 100)
    r.value = 'b'
    expect(r.value).toBe('a')
    vi.advanceTimersByTime(99)
    expect(r.value).toBe('a')
    vi.advanceTimersByTime(1)
    expect(r.value).toBe('b')
  })

  it('only commits the latest of a rapid burst', () => {
    const r = useDebouncedRef(0, 50)
    r.value = 1
    r.value = 2
    r.value = 3
    vi.advanceTimersByTime(50)
    expect(r.value).toBe(3)
  })

  it('resets the window on subsequent sets', () => {
    const r = useDebouncedRef('a', 100)
    r.value = 'b'
    vi.advanceTimersByTime(60)
    r.value = 'c'
    vi.advanceTimersByTime(60)
    expect(r.value).toBe('a')
    vi.advanceTimersByTime(40)
    expect(r.value).toBe('c')
  })

  it('triggers reactive watchers exactly once per commit', () => {
    const scope = effectScope()
    const seen: unknown[] = []
    scope.run(() => {
      const r = useDebouncedRef('a', 100)
      watch(r, (v) => seen.push(v), { flush: 'sync' })
      r.value = 'b'
      r.value = 'c'
      vi.advanceTimersByTime(100)
    })
    scope.stop()
    expect(seen).toEqual(['c'])
  })

  it('uses default delay of 300ms when omitted', () => {
    const r = useDebouncedRef('a')
    r.value = 'b'
    vi.advanceTimersByTime(299)
    expect(r.value).toBe('a')
    vi.advanceTimersByTime(1)
    expect(r.value).toBe('b')
  })
})
