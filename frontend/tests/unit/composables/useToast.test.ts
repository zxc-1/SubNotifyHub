import { describe, it, expect, beforeEach, vi } from 'vitest'
import { useToast } from '@/composables/useToast'

const toast = useToast()

function reset() {
  toast.items.splice(0, toast.items.length)
}

describe('useToast pause/resume', () => {
  beforeEach(() => {
    reset()
    vi.useFakeTimers()
  })

  it('auto-dismisses after its duration', () => {
    toast.info('hi', { duration: 3000 })
    expect(toast.items.length).toBe(1)
    vi.advanceTimersByTime(3000)
    expect(toast.items.length).toBe(0)
  })

  it('does not dismiss while paused', () => {
    const id = toast.info('hover me', { duration: 3000 })
    vi.advanceTimersByTime(1000)
    toast.pause(id)
    vi.advanceTimersByTime(10000)
    // 暂停期间不应消失
    expect(toast.items.length).toBe(1)
  })

  it('restarts the full countdown on resume', () => {
    const id = toast.info('hover me', { duration: 3000 })
    toast.pause(id)
    vi.advanceTimersByTime(10000)
    toast.resume(id)
    vi.advanceTimersByTime(2999)
    expect(toast.items.length).toBe(1)
    vi.advanceTimersByTime(1)
    expect(toast.items.length).toBe(0)
  })
})
