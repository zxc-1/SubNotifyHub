import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/errors'
import { makeHealth } from '../../../fixtures/media/jobs'

const health = vi.fn()
vi.mock('@/api/media/system', () => ({ tryUseMediaSystemApi: () => ({ health }) }))

const { useMediaJobActivity, _resetMediaJobActivityForTest } =
  await import('@/features/media/useMediaJobActivity')

describe('原生媒体任务「进行中」小圆点的数据源', () => {
  beforeEach(() => {
    _resetMediaJobActivityForTest()
    health.mockReset()
  })

  it('执行中、等待转存、核实中、取消中有一个大于 0 就点亮', async () => {
    const activity = useMediaJobActivity()
    for (const state of ['running', 'waiting_external', 'reconciling', 'cancel_requested']) {
      _resetMediaJobActivityForTest()
      health.mockResolvedValueOnce(makeHealth({ job_counts: { [state]: 1, queued: 3 } }))
      await activity.refresh()
      expect(activity.active.value, state).toBe(true)
    }
  })

  it('只有排队的不亮；读不到 /health 也不亮', async () => {
    const activity = useMediaJobActivity()
    health.mockResolvedValueOnce(makeHealth({ job_counts: { queued: 3, running: 0 } }))
    await activity.refresh()
    expect(activity.active.value).toBe(false)

    _resetMediaJobActivityForTest()
    health.mockRejectedValueOnce(new ApiError('不可用', 503, 'MEDIA_RUNTIME_UNAVAILABLE'))
    await activity.refresh()
    expect(activity.active.value).toBe(false)
  })

  it('5 秒内重复刷新只请求一次，force 时照样请求', async () => {
    health.mockResolvedValue(makeHealth({ job_counts: { running: 1 } }))
    const activity = useMediaJobActivity()
    await activity.refresh()
    await activity.refresh()
    expect(health).toHaveBeenCalledTimes(1)
    await activity.refresh({ force: true })
    expect(health).toHaveBeenCalledTimes(2)
  })
})
