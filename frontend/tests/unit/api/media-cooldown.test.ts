import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/errors'
import {
  _resetCooldownsForTest,
  cooldownFromError,
  cooldownLeft,
  startCooldown,
} from '@/api/media/cooldown'

describe('被限流后的倒计时', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    _resetCooldownsForTest()
  })
  afterEach(() => {
    _resetCooldownsForTest()
    vi.useRealTimers()
  })

  it('按秒倒数，到点就能再点', async () => {
    startCooldown('retry:job_1', 3)
    expect(cooldownLeft('retry:job_1')).toBe(3)
    expect(cooldownLeft('retry:job_2')).toBe(0)
    await vi.advanceTimersByTimeAsync(1_000)
    expect(cooldownLeft('retry:job_1')).toBe(2)
    await vi.advanceTimersByTimeAsync(2_000)
    expect(cooldownLeft('retry:job_1')).toBe(0)
  })

  it('只有 429 开始倒计时，秒数按 Retry-After；别的错误不算', () => {
    const limited = new ApiError('限流', 429, 'PROVIDER_RATE_LIMITED', {}, undefined, 20)
    expect(cooldownFromError('cancel:job_1', limited)).toBe(true)
    expect(cooldownLeft('cancel:job_1')).toBe(20)
    const conflict = new ApiError('冲突', 409, 'REVISION_CONFLICT')
    expect(cooldownFromError('retry:job_1', conflict)).toBe(false)
    expect(cooldownLeft('retry:job_1')).toBe(0)
  })
})
