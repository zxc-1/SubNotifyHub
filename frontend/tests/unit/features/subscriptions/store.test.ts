import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { reactive } from 'vue'
import type { MediaEvent } from '@/api/media/events'
import { WriteOutcomeUnknownError, type WriteIntent } from '@/api/media/request'
import type { SubscriptionView } from '@/types/media'
import {
  makeMovieSubscription,
  makeSubscription,
  makeSubscriptionPage,
} from '../../../fixtures/media/subscriptions'

type Handler = (events: MediaEvent[]) => void

const stream = {
  state: reactive({ status: 'idle', degraded: false, lastEventId: null as number | null }),
  handlers: [] as Handler[],
  resync: [] as Array<() => unknown>,
  degraded: [] as Array<(degraded: boolean) => void>,
  started: [] as Array<number | null>,
  subscribe: vi.fn((_filter: unknown, handler: Handler) => {
    stream.handlers.push(handler)
    return () => void (stream.handlers = stream.handlers.filter((h) => h !== handler))
  }),
  onResync: vi.fn((handler: () => unknown) => {
    stream.resync.push(handler)
    return () => void (stream.resync = stream.resync.filter((h) => h !== handler))
  }),
  onDegraded: vi.fn((handler: (degraded: boolean) => void) => {
    stream.degraded.push(handler)
    return () => void (stream.degraded = stream.degraded.filter((h) => h !== handler))
  }),
  start: vi.fn((cursor: number | null) => {
    stream.started.push(cursor)
    stream.state.status = 'open'
  }),
  stop: vi.fn(),
  stopIfUnused: vi.fn(() => {
    if (stream.handlers.length === 0) stream.state.status = 'stopped'
  }),
  emit(events: Partial<MediaEvent>[]) {
    for (const h of stream.handlers) h(events as MediaEvent[])
  },
}
vi.mock('@/api/media/events', () => ({ useMediaEvents: () => stream }))

const net = { list: vi.fn(), get: vi.fn(), send: vi.fn() }
vi.mock('@/features/subscriptions/api', async () => {
  const actual = await vi.importActual<typeof import('@/features/subscriptions/api')>(
    '@/features/subscriptions/api',
  )
  return {
    subscriptionIntents: actual.subscriptionIntents,
    useSubscriptionsApi: () => ({ ...net, ...actual.subscriptionIntents }),
  }
})

const { useSubscriptionsStore, subKey } = await import('@/features/subscriptions/store')
const { ApiError } = await import('@/api/errors')
const { _resetCooldownsForTest } = await import('@/api/media/cooldown')

const subA = () => makeSubscription({ subscription_id: 'sub_a', title: '绝命毒师' })
const subC = () => makeMovieSubscription({ subscription_id: 'sub_c', title: '沙丘' })

function subEvent(id: string, payload: Record<string, unknown>): Partial<MediaEvent> {
  return { event_id: 1, event_type: 'subscription.updated', subscription_id: id, payload }
}

function jobEvent(
  type: string,
  jobId: string,
  subId: string,
  payload: Record<string, unknown>,
): Partial<MediaEvent> {
  return { event_id: 2, event_type: type, job_id: jobId, subscription_id: subId, payload }
}

/** 假的发送：按路径给结果，和真的 sendIntent 一样改意图状态 */
function serveWrites(results: Record<string, unknown>) {
  net.send.mockImplementation(async (intent: WriteIntent) => {
    const hit = Object.entries(results).find(([path]) => intent.path.endsWith(path))
    if (!hit) throw new Error(`没有准备 ${intent.method} ${intent.path} 的结果`)
    const value = hit[1]
    intent.state = value instanceof Error ? 'failed' : 'accepted'
    if (value instanceof Error) throw value
    return value
  })
}

/** 假的详情：按订阅 ID 给 */
function serveGets(subs: Record<string, SubscriptionView>) {
  net.get.mockImplementation(async (id: string) => {
    const sub = subs[id]
    if (!sub) throw new ApiError('没有这个订阅', 404, 'NOT_FOUND')
    return sub
  })
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.useFakeTimers()
  stream.handlers = []
  stream.resync = []
  stream.degraded = []
  stream.started = []
  stream.state.status = 'idle'
  for (const fn of [net.list, net.get, net.send, stream.start, stream.stopIfUnused, stream.stop])
    fn.mockClear()
  net.list.mockReset()
  net.get.mockReset()
  net.send.mockReset()
  _resetCooldownsForTest()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('订阅列表', () => {
  it('先订阅事件再读第一页，再从列表给的游标开事件流；空的筛选不带', async () => {
    net.list.mockResolvedValue(makeSubscriptionPage([subA(), subC()], 'sub_c'))
    const store = useSubscriptionsStore()
    store.enter()
    expect(stream.handlers).toHaveLength(1)
    await store.startList()
    expect(net.list.mock.calls[0][0]).toEqual({ limit: 60 })
    expect(store.list.map((s) => s.subscription_id)).toEqual(['sub_a', 'sub_c'])
    expect(store.hasMore).toBe(true)
    expect(stream.started).toEqual([200])
  })

  it('筛选变了从头读，晚到的旧结果丢掉；加载更多接在后面并去重', async () => {
    let release!: (v: unknown) => void
    net.list
      .mockImplementationOnce(() => new Promise((resolve) => (release = resolve)))
      .mockResolvedValueOnce(makeSubscriptionPage([subA()], 'sub_a'))
      .mockResolvedValueOnce(makeSubscriptionPage([subA(), subC()]))
    const store = useSubscriptionsStore()
    store.enter()
    const first = store.loadList()
    await store.setFilters({ title: ' 毒 ', lifecycle: 'paused', media_type: 'tv' })
    release(makeSubscriptionPage([subC()]))
    await first
    expect(net.list.mock.calls[1][0]).toEqual({
      limit: 60,
      title: '毒',
      lifecycle: 'paused',
      media_type: 'tv',
    })
    expect(store.list.map((s) => s.subscription_id)).toEqual(['sub_a'])
    await store.loadMore()
    expect(net.list.mock.calls[2][0]).toMatchObject({ cursor: 'sub_a' })
    expect(store.list.map((s) => s.subscription_id)).toEqual(['sub_a', 'sub_c'])
    expect(store.hasMore).toBe(false)
  })

  it('读失败记下错误，不开事件流', async () => {
    net.list.mockRejectedValue(new ApiError('服务暂时不可用', 503, 'MEDIA_WORKFLOWS_DISABLED'))
    const store = useSubscriptionsStore()
    store.enter()
    await store.startList()
    expect(store.listError).toBeInstanceOf(ApiError)
    expect(stream.started).toEqual([])
  })
})

describe('事件', () => {
  async function loaded(items: SubscriptionView[], next: string | null = null) {
    net.list.mockResolvedValue(makeSubscriptionPage(items, next))
    const store = useSubscriptionsStore()
    store.enter()
    await store.startList()
    return store
  }

  it('带 revision 的变更按版本合并生命周期，旧版本丢掉，再补读一次详情', async () => {
    const store = await loaded([subA()])
    net.get.mockResolvedValue({ ...subA(), lifecycle: 'paused', revision: 4, next_run_at: null })
    stream.emit([
      subEvent('sub_a', { state: 'paused', revision: 4, kind: 'media.subscription.paused' }),
    ])
    expect(store.find('sub_a')).toMatchObject({ lifecycle: 'paused', revision: 4 })
    stream.emit([subEvent('sub_a', { state: 'active', revision: 3 })])
    expect(store.find('sub_a')?.lifecycle).toBe('paused')
    await vi.advanceTimersByTimeAsync(300)
    expect(net.get).toHaveBeenCalledTimes(1)
    expect(store.find('sub_a')?.next_run_at).toBeNull()
  })

  it('默认筛选不含已归档：归档后从列表移走；别处新建、落在已加载范围里的补读后按 ID 插进去', async () => {
    const store = await loaded([subA(), subC()])
    stream.emit([subEvent('sub_c', { state: 'archived', revision: 4 })])
    expect(store.list.map((s) => s.subscription_id)).toEqual(['sub_a'])
    serveGets({ sub_b: makeSubscription({ subscription_id: 'sub_b', title: '风骚律师' }) })
    stream.emit([
      subEvent('sub_b', { state: 'active', revision: 1, kind: 'media.subscription.created' }),
    ])
    await vi.advanceTimersByTimeAsync(300)
    // 移出列表的 sub_c 不再补读
    expect(net.get.mock.calls.map(([id]) => id)).toEqual(['sub_b'])
    expect(store.list.map((s) => s.subscription_id)).toEqual(['sub_a', 'sub_b'])
  })

  it('还有下一页时，ID 排在已加载范围之后的新订阅不插（加载更多时会读到）', async () => {
    const store = await loaded([subA()], 'sub_a')
    stream.emit([subEvent('sub_z', { state: 'active', revision: 1 })])
    await vi.advanceTimersByTimeAsync(300)
    expect(net.get).not.toHaveBeenCalled()
    expect(store.list).toHaveLength(1)
  })

  it('一轮运行结束的那条不带 revision：补读，详情页的季集和运行记录跟着重读', async () => {
    const store = await loaded([subA()])
    net.get.mockResolvedValue({ ...subA(), last_outcome: 'no_update' })
    stream.emit([subEvent('sub_a', { outcome: 'no_update', counts: {} })])
    expect(store.changeTick('sub_a')).toBe(1)
    await vi.advanceTimersByTimeAsync(300)
    expect(store.find('sub_a')?.last_outcome).toBe('no_update')
  })

  it('订阅运行任务：新的一轮更新卡片上的当前任务；结束时补读并让详情重读；旧版本丢掉', async () => {
    const store = await loaded([subA()])
    net.get.mockResolvedValue({ ...subA(), latest_job_id: 'job_2', latest_job_state: 'succeeded' })
    stream.emit([
      jobEvent('job.created', 'job_2', 'sub_a', {
        kind: 'subscription.run',
        state: 'queued',
        revision: 1,
      }),
    ])
    expect(store.find('sub_a')).toMatchObject({
      latest_job_id: 'job_2',
      latest_job_state: 'queued',
    })
    stream.emit([
      jobEvent('job.updated', 'job_2', 'sub_a', {
        kind: 'subscription.run',
        state: 'running',
        revision: 3,
      }),
      jobEvent('job.updated', 'job_2', 'sub_a', {
        kind: 'subscription.run',
        state: 'queued',
        revision: 2,
      }),
    ])
    expect(store.find('sub_a')?.latest_job_state).toBe('running')
    stream.emit([
      jobEvent('job.finished', 'job_2', 'sub_a', {
        kind: 'subscription.run',
        state: 'succeeded',
        revision: 5,
      }),
    ])
    expect(store.changeTick('sub_a')).toBe(1)
    await vi.advanceTimersByTimeAsync(300)
    expect(net.get).toHaveBeenCalledTimes(1)
  })

  it('别的订阅类任务（搜索预览等）结束只让详情重读，不动卡片上的当前任务', async () => {
    const store = await loaded([subA()])
    stream.emit([
      jobEvent('job.finished', 'job_s', 'sub_a', {
        kind: 'subscription.search',
        state: 'succeeded',
        revision: 2,
      }),
    ])
    expect(store.find('sub_a')?.latest_job_id).toBe('job_1')
    expect(store.changeTick('sub_a')).toBe(1)
    await vi.advanceTimersByTimeAsync(300)
    expect(net.get).not.toHaveBeenCalled()
  })

  it('游标过期：重读列表第一页和打开着的详情，返回新游标', async () => {
    const store = await loaded([subA()])
    net.get.mockResolvedValue(subC())
    await store.openDetail('sub_c')
    net.list.mockResolvedValue({ ...makeSubscriptionPage([subA()]), event_cursor: 321 })
    const cursor = await stream.resync[0]()
    expect(cursor).toBe(321)
    expect(net.get).toHaveBeenCalledTimes(2)
    expect(store.changeTick('sub_c')).toBe(1)
  })

  it('事件流降级时，当前任务没结束的订阅每 5 秒补读一次', async () => {
    const store = await loaded([
      { ...subA(), latest_job_state: 'running' },
      { ...subC(), latest_job_state: 'succeeded' },
    ])
    net.get.mockResolvedValue({ ...subA(), latest_job_state: 'running' })
    for (const h of stream.degraded) h(true)
    await vi.advanceTimersByTimeAsync(5_300)
    expect(net.get.mock.calls.map(([id]) => id)).toEqual(['sub_a'])
    for (const h of stream.degraded) h(false)
    await vi.advanceTimersByTimeAsync(10_000)
    expect(net.get).toHaveBeenCalledTimes(1)
    expect(store.list).toHaveLength(2)
  })
})

describe('进出页面', () => {
  it('直接打开详情、事件流还没开：先读一页列表拿游标，再读订阅，再开流', async () => {
    net.list.mockResolvedValue({ ...makeSubscriptionPage([]), event_cursor: 77 })
    net.get.mockResolvedValue(subA())
    const store = useSubscriptionsStore()
    store.enter()
    const sub = await store.openDetail('sub_a')
    expect(net.list.mock.calls[0][0]).toEqual({ limit: 1 })
    expect(net.list.mock.invocationCallOrder[0]).toBeLessThan(net.get.mock.invocationCallOrder[0])
    expect(sub?.title).toBe('绝命毒师')
    expect(stream.started).toEqual([77])
  })

  it('事件流开着时打开详情不再读列表；订阅不存在返回 null', async () => {
    stream.state.status = 'open'
    net.get.mockRejectedValue(new ApiError('没有这个订阅', 404, 'NOT_FOUND'))
    const store = useSubscriptionsStore()
    store.enter()
    expect(await store.openDetail('sub_x')).toBeNull()
    expect(net.list).not.toHaveBeenCalled()
  })

  it('离开 2 秒后才退订、按需关流；2 秒内回来（列表和详情来回切）不断流', async () => {
    net.list.mockResolvedValue(makeSubscriptionPage([subA()]))
    const store = useSubscriptionsStore()
    store.enter()
    await store.startList()
    store.leave()
    await vi.advanceTimersByTimeAsync(1_000)
    store.enter()
    await vi.advanceTimersByTimeAsync(5_000)
    expect(stream.handlers).toHaveLength(1)
    expect(stream.stopIfUnused).not.toHaveBeenCalled()
    store.leave()
    await vi.advanceTimersByTimeAsync(2_000)
    expect(stream.handlers).toHaveLength(0)
    expect(stream.resync).toHaveLength(0)
    expect(stream.stopIfUnused).toHaveBeenCalledTimes(1)
    expect(stream.stop).not.toHaveBeenCalled()
  })
})

describe('写操作', () => {
  async function withList() {
    net.list.mockResolvedValue(makeSubscriptionPage([subA(), subC()]))
    const store = useSubscriptionsStore()
    store.enter()
    await store.startList()
    return store
  }

  it('立即运行按回执更新当前任务；暂停按返回的订阅更新', async () => {
    const store = await withList()
    serveWrites({
      '/sub_a/run': { job_id: 'job_9', state: 'queued', attempt_no: 1, revision: 1, created: true },
      '/sub_a/pause': { ...subA(), lifecycle: 'paused', revision: 4 },
    })
    const receipt = await store.run(subA())
    expect(receipt.created).toBe(true)
    expect(store.find('sub_a')).toMatchObject({
      latest_job_id: 'job_9',
      latest_job_state: 'queued',
    })
    await store.pause(subA())
    expect(store.find('sub_a')).toMatchObject({ lifecycle: 'paused', revision: 4 })
    expect(net.send.mock.calls[1][0].body).toEqual({ expected_revision: 3 })
  })

  it('版本冲突：先重读订阅再把错误交给页面', async () => {
    const store = await withList()
    serveWrites({ '/sub_a/resume': new ApiError('已被其他操作修改', 409, 'REVISION_CONFLICT') })
    net.get.mockResolvedValue({ ...subA(), revision: 7 })
    await expect(store.resume(subA())).rejects.toMatchObject({ code: 'REVISION_CONFLICT' })
    expect(store.find('sub_a')?.revision).toBe(7)
  })

  it('结果未知：再点同一个动作沿用同一个幂等键；页面能查到结果未知的意图', async () => {
    const store = await withList()
    net.send.mockImplementationOnce(async (intent: WriteIntent) => {
      intent.state = 'unknown'
      throw new WriteOutcomeUnknownError(intent, new Error('断网'))
    })
    await expect(store.pause(subA())).rejects.toBeInstanceOf(WriteOutcomeUnknownError)
    expect(store.intentFor('pause', 'sub_a')?.state).toBe('unknown')
    serveWrites({ '/sub_a/pause': { ...subA(), lifecycle: 'paused', revision: 4 } })
    await store.pause(subA())
    expect(net.send.mock.calls[1][0].key).toBe(net.send.mock.calls[0][0].key)
    expect(store.intentFor('pause', 'sub_a')).toBeUndefined()
    expect(subKey('pause', 'sub_a')).toBe('subscription:pause:sub_a')
  })

  it('批量：updated 的按动作改生命周期和版本，failed 的原样返回；一次超过 200 个直接拒绝', async () => {
    const store = await withList()
    serveWrites({
      '/subscriptions/batch-archive': {
        items: [
          { subscription_id: 'sub_a', status: 'updated', revision: 4 },
          { subscription_id: 'sub_c', status: 'failed', reason: 'JOB_ALREADY_ACTIVE' },
        ],
      },
    })
    net.get.mockResolvedValue({ ...subA(), lifecycle: 'archived', revision: 4 })
    const items = await store.batch('archive', [subA(), subC()])
    expect(items[1]).toEqual({
      subscription_id: 'sub_c',
      status: 'failed',
      reason: 'JOB_ALREADY_ACTIVE',
    })
    expect(store.find('sub_a')).toMatchObject({ lifecycle: 'archived', revision: 4 })
    expect(store.list.map((s) => s.subscription_id)).toEqual(['sub_c'])
    const many = Array.from({ length: 201 }, (_, i) =>
      makeSubscription({ subscription_id: `s${i}` }),
    )
    await expect(store.batch('pause', many)).rejects.toThrow('200')
  })

  it('预读：批量结果里没缓存的订阅补读名称，已有的不读；列表已读完时符合筛选的插进列表', async () => {
    const store = await withList()
    serveGets({ sub_z: makeSubscription({ subscription_id: 'sub_z', title: '黑袍纠察队' }) })
    store.prefetch(['sub_a', 'sub_z'])
    await vi.advanceTimersByTimeAsync(300)
    expect(net.get.mock.calls.map(([id]) => id)).toEqual(['sub_z'])
    expect(store.find('sub_z')?.title).toBe('黑袍纠察队')
    expect(store.list.map((s) => s.subscription_id)).toEqual(['sub_a', 'sub_c', 'sub_z'])
  })

  it('新建：返回的订阅进缓存，带了第一轮就记成当前任务；结果未知再点同样的内容沿用同一个键', async () => {
    const store = await withList()
    const created = makeSubscription({
      subscription_id: 'sub_b',
      title: '风骚律师',
      latest_job_id: null,
    })
    net.send.mockImplementationOnce(async (intent: WriteIntent) => {
      intent.state = 'unknown'
      throw new WriteOutcomeUnknownError(intent, new Error('断网'))
    })
    const body = { media_type: 'tv' as const, tmdb_id: 60059, title: '风骚律师' }
    await expect(store.create(body, '风骚律师')).rejects.toBeInstanceOf(WriteOutcomeUnknownError)
    serveWrites({
      '/subscriptions': {
        subscription: created,
        initial_job: {
          job_id: 'job_b1',
          state: 'queued',
          attempt_no: 1,
          revision: 1,
          created: true,
        },
      },
    })
    const result = await store.create(body, '风骚律师')
    expect(net.send.mock.calls[1][0].key).toBe(net.send.mock.calls[0][0].key)
    expect(result.subscription.subscription_id).toBe('sub_b')
    expect(store.find('sub_b')).toMatchObject({
      latest_job_id: 'job_b1',
      latest_job_state: 'queued',
    })
    // 列表已读完、符合筛选：按 ID 插进去
    expect(store.list.map((s) => s.subscription_id)).toEqual(['sub_a', 'sub_b', 'sub_c'])
  })

  it('改自选来源后用返回的版本号更新订阅，再补读一次', async () => {
    const store = await withList()
    serveWrites({ '/sub_a/sources': { revision: 4, source: null } })
    net.get.mockResolvedValue({ ...subA(), revision: 4 })
    await store.addSource(subA(), { url: 'https://115.com/s/abc', password: 'x1y2' })
    expect(net.send.mock.calls[0][0].sensitive).toBe(true)
    expect(store.find('sub_a')?.revision).toBe(4)
    await vi.advanceTimersByTimeAsync(300)
    expect(net.get).toHaveBeenCalledWith('sub_a')
  })
})
