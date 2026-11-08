// 媒体管理页头的「进行中」呼吸点：在任意媒体子页都能看到秒传是否有任务在跑。
// 只取计数（limit=1 + 全量 status_counts），不拉列表；短时间内切页不重复请求；请求失败时不亮点也不报错。

import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp } from 'vue'
import type { ApiClient } from '@/api/client'
import { API_KEY } from '@/composables/useApi'

const { useMediaActivity, _resetMediaActivityForTest } = await import('@/features/media/useMediaActivity')

function withApi(get: ReturnType<typeof vi.fn>) {
  const app = createApp({})
  app.provide(API_KEY, { get } as unknown as ApiClient)
  return app.runWithContext(() => useMediaActivity())
}

function page(status_counts: Record<string, number>) {
  return { success: true, data: { items: [], next_cursor: null, status_counts } }
}

describe('useMediaActivity', () => {
  beforeEach(() => {
    _resetMediaActivityForTest()
    vi.useRealTimers()
  })

  it('秒传有运行中的任务（不含等待确认）时 rapid 为 true，只请求一条', async () => {
    const get = vi.fn().mockResolvedValue(page({ uploading: 1, awaiting_confirmation: 2, success: 9 }))
    const activity = withApi(get)

    await activity.refresh()

    expect(get).toHaveBeenCalledWith('/api/netdisk-rapid/tasks', { limit: 1 }, expect.anything())
    expect(activity.rapid.value).toBe(true)
  })

  it('只有等待确认和终态任务时不亮点', async () => {
    const activity = withApi(vi.fn().mockResolvedValue(page({ awaiting_confirmation: 1, failed: 3, success: 2 })))

    await activity.refresh()

    expect(activity.rapid.value).toBe(false)
  })

  it('5 秒内重复 refresh 不重复请求；force 时照常请求', async () => {
    const get = vi.fn().mockResolvedValue(page({ pending: 1 }))
    const activity = withApi(get)

    await activity.refresh()
    await activity.refresh()
    expect(get).toHaveBeenCalledTimes(1)

    await activity.refresh({ force: true })
    expect(get).toHaveBeenCalledTimes(2)
  })

  it('请求失败时保持 false，不抛错', async () => {
    const activity = withApi(vi.fn().mockRejectedValue(new Error('秒传未启用')))

    await expect(activity.refresh()).resolves.toBeUndefined()
    expect(activity.rapid.value).toBe(false)
  })
})
