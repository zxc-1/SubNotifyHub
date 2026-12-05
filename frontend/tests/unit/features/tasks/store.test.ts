import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { MediaEvent } from '@/api/media/events'
import { pendingWrites } from '@/api/media/request'
import type { JobView } from '@/types/media'
import {
  makeDedupTask,
  makeHealth,
  makeJob,
  makeRapidTask,
  makeSummary,
} from '../../../fixtures/media/jobs'

type Handler = (events: MediaEvent[]) => void

const stream = {
  state: { status: 'idle', degraded: false, lastEventId: null },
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
  start: vi.fn((cursor: number | null) => void stream.started.push(cursor)),
  stop: vi.fn(),
  emit(events: Partial<MediaEvent>[]) {
    for (const h of stream.handlers) h(events as MediaEvent[])
  },
  degrade(on: boolean) {
    for (const h of stream.degraded) h(on)
  },
}
vi.mock('@/api/media/events', () => ({ useMediaEvents: () => stream }))

const ws = {
  channels: new Map<string, () => void>(),
  subscribe: vi.fn((channel: string, handler: () => void) => {
    ws.channels.set(channel, handler)
    return () => void ws.channels.delete(channel)
  }),
  push(channel: string) {
    ws.channels.get(channel)?.()
  },
}
vi.mock('@/composables/useWebSocket', () => ({ useWebSocket: () => ws }))

const system = {
  health: vi.fn(),
  config: vi.fn(),
  queueIntent: vi.fn(),
  configIntent: vi.fn(),
  send: vi.fn(),
}
vi.mock('@/api/media/system', () => ({ useMediaSystemApi: () => system, MEDIA_API: '/api/media' }))

const net = {
  enginePage: vi.fn(),
  jobs: vi.fn(),
  job: vi.fn(),
  jobEvents: vi.fn(),
  deliveries: vi.fn(),
  delivery: vi.fn(),
  send: vi.fn(),
}
vi.mock('@/features/tasks/api', async () => {
  const actual =
    await vi.importActual<typeof import('@/features/tasks/api')>('@/features/tasks/api')
  return { taskIntents: actual.taskIntents, useTasksApi: () => ({ ...net, ...actual.taskIntents }) }
})

const { useTasksStore, ENGINE_LIMIT } = await import('@/features/tasks/store')
const { writeKey } = await import('@/features/tasks/writeKeys')
const { ApiError } = await import('@/api/errors')
const { cooldownLeft, _resetCooldownsForTest } = await import('@/api/media/cooldown')

// 看板一共五个请求：「进行中」「需要处理」各用逗号分隔的多个状态合成一次（B6），排队、延后各一次；
// 再按状态读一次排队中和等待重试的：view=queue 只给此刻能领取的，暂停领取时是空的
const BOARD_QUERIES = [
  'cancel_requested,reconciling,running,waiting_external',
  'delayed',
  'failed,partial_success,waiting_review',
  'queue',
  'queued,waiting_retry',
]

function page(items: JobView[], extra: Record<string, unknown> = {}) {
  return { items, next_cursor: null, total: null, ...extra }
}

/**
 * 按状态（或 view）返回任务列表；state 可以是逗号分隔的多个状态，返回各状态任务的并集。
 * cursors 给哪个状态带 event_cursor：合成的请求里有这个状态，这一页就带它。
 */
function serve(byState: Record<string, JobView[]>, cursors: Record<string, number> = {}) {
  net.jobs.mockImplementation(async (q: { view?: string; state?: string }) => {
    const keys = q.state ? q.state.split(',') : [q.view ?? '']
    const cursor = keys.map((key) => cursors[key]).find((c) => c !== undefined)
    const extra = cursor !== undefined ? { event_cursor: cursor } : {}
    return page(
      keys.flatMap((key) => byState[key] ?? []),
      extra,
    )
  })
}

function config(workerConcurrency: number) {
  return { revision: 1, secret_status: {}, values: { worker_concurrency: workerConcurrency } }
}

const finishedScan = () =>
  makeDedupTask({ native_state: 'completed', actions: { cancel: false, retry: false } })

function serveEngines(rapid = [makeRapidTask()], dedup = [finishedScan()]) {
  const summary = makeSummary(rapid, dedup)
  net.enginePage.mockImplementation(async (engine: 'rapid' | 'dedup') => summary[engine])
}

describe('任务中心 store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-04T12:00:00Z'))
    stream.handlers = []
    stream.resync = []
    stream.degraded = []
    stream.started = []
    ws.channels.clear()
    for (const fn of [...Object.values(net), ...Object.values(system)]) fn.mockReset()
    const fakes = [stream.subscribe, stream.onResync, stream.onDegraded, stream.start, stream.stop]
    for (const fn of [...fakes, ws.subscribe]) fn.mockClear()
    serveEngines()
    system.health.mockResolvedValue(makeHealth())
    system.config.mockResolvedValue(config(2))
    _resetCooldownsForTest()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('按状态读任务并分区；超过 72 小时的失败不进「需要处理」', async () => {
    serve({
      running: [makeJob({ job_id: 'run' })],
      waiting_review: [makeJob({ job_id: 'review', state: 'waiting_review' })],
      failed: [
        makeJob({ job_id: 'fresh-fail', state: 'failed', finished_at: '2026-12-04T10:00:00Z' }),
        makeJob({ job_id: 'old-fail', state: 'failed', finished_at: '2026-11-20T10:00:00Z' }),
      ],
      reconciling: [
        makeJob({
          job_id: 'unsure',
          state: 'reconciling',
          effects: { verified_files: 1, committed_artifacts: 0, unknown_operations: 1 },
        }),
      ],
      queue: [makeJob({ job_id: 'q1', state: 'queued', queue_position: 1 })],
      delayed: [
        makeJob({ job_id: 'later', state: 'waiting_retry', available_at: '2026-12-04T13:00:00Z' }),
      ],
    })
    const store = useTasksStore()
    await store.loadBoard()

    const queried = net.jobs.mock.calls
      .map(([q]) => q.state?.split(',').sort().join(',') ?? q.view)
      .sort()
    expect(queried).toEqual(BOARD_QUERIES)
    // 「需要处理」三种状态共用一页：用后端允许的最大页，免得待确认的被更新的失败挤出去
    const attentionQuery = net.jobs.mock.calls.find(([q]) => q.state?.includes('waiting_review'))
    expect(attentionQuery?.[0].limit).toBe(200)
    const attention = store.lanes.attention.map((j) => j.job_id).sort()
    expect(attention).toEqual(['fresh-fail', 'review', 'unsure'])
    expect(store.lanes.running.map((j) => j.job_id)).toEqual(['run'])
    expect(store.queued.map((j) => j.job_id)).toEqual(['q1'])
    expect(store.delayed.map((j) => j.job_id)).toEqual(['later'])
    expect(store.rapid.map((t) => t.task_id)).toEqual(['rapid_1'])
    expect(store.lanes.rapid.map((t) => t.task_id)).toEqual(['rapid_1'])
    expect(store.lanes.dedup).toEqual([])
    expect(store.health?.queue_revision).toBe(7)
  })

  it('读调度台时顺带读任务设置里的同时执行数，调度条拿它当执行中的上限', async () => {
    serve({})
    system.config.mockResolvedValue(config(1))
    const store = useTasksStore()
    await store.loadBoard()
    expect(store.capacity).toBe(1)

    system.config.mockRejectedValue(new Error('boom'))
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    await store.loadBoard()
    expect(store.capacity).toBe(1)
    expect(warn).toHaveBeenCalledTimes(1)
    warn.mockRestore()
  })

  it('秒传、去重失败且能重试的任务进「需要处理」；超过 72 小时的和还在跑的不进', async () => {
    serve({})
    const failedRapid = makeRapidTask({
      task_id: 'r-fail',
      native_state: 'failed',
      actions: { cancel: false, retry: true },
      updated_at: '2026-12-04T10:00:00Z',
    })
    const oldRapid = makeRapidTask({
      task_id: 'r-old',
      native_state: 'failed',
      actions: { cancel: false, retry: true },
      updated_at: '2026-11-20T10:00:00Z',
    })
    const failedScan = makeDedupTask({
      task_id: 'd-fail',
      native_state: 'failed',
      actions: { cancel: false, retry: true },
      completed_at: '2026-12-04T11:00:00Z',
    })
    serveEngines([makeRapidTask(), failedRapid, oldRapid], [failedScan])
    const store = useTasksStore()
    await store.loadBoard()
    expect(store.lanes.attentionExternal.map((t) => t.task_id)).toEqual(['d-fail', 'r-fail'])
    expect(store.lanes.rapid.map((t) => t.task_id)).toEqual(['rapid_1'])
  })

  it('被限流（429）的动作按 Retry-After 倒计时，键和结果未知意图同一套', async () => {
    serve({ failed: [makeJob({ job_id: 'f', state: 'failed', actions: { retry: true } })] })
    const store = useTasksStore()
    await store.loadBoard()
    net.send.mockRejectedValueOnce(
      new ApiError('请求太频繁', 429, 'PROVIDER_RATE_LIMITED', {}, undefined, 15),
    )
    net.job.mockResolvedValue(makeJob({ job_id: 'f', state: 'failed' }))
    await expect(store.retry(store.findJob('f')!)).rejects.toBeInstanceOf(ApiError)
    expect(cooldownLeft(writeKey.job('retry', 'f'))).toBe(15)
    expect(cooldownLeft(writeKey.job('cancel', 'f'))).toBe(0)
  })

  it('有任务离开或进入排队后重读排队视图，位置换成新的 queue_position', async () => {
    const queued = (id: string, position: number, created: string) =>
      makeJob({
        job_id: id,
        state: 'queued',
        revision: 1,
        priority: 50,
        queue_position: position,
        created_at: created,
      })
    serve({
      queue: [queued('a', 1, '2026-12-04T10:00:00Z'), queued('b', 2, '2026-12-04T11:00:00Z')],
    })
    const store = useTasksStore()
    await store.start()
    expect(store.queued.map((j) => [j.job_id, j.queue_position])).toEqual([
      ['a', 1],
      ['b', 2],
    ])

    net.job.mockResolvedValue(makeJob({ job_id: 'a', state: 'running', revision: 2 }))
    serve({ queue: [queued('b', 1, '2026-12-04T11:00:00Z')] })
    stream.emit([
      { event_type: 'job.updated', job_id: 'a', payload: { revision: 2, state: 'running' } },
    ])
    await vi.advanceTimersByTimeAsync(2000)

    expect(store.queued.map((j) => [j.job_id, j.queue_position])).toEqual([['b', 1]])
    expect(net.jobs.mock.calls.filter(([q]) => q.view === 'queue')).toHaveLength(2)
    store.stop()
  })

  it('排队按优先级、创建时间排；到点的延后任务挪进排队', async () => {
    serve({
      queue: [
        makeJob({
          job_id: 'low',
          state: 'queued',
          priority: 10,
          created_at: '2026-12-04T07:00:00Z',
        }),
        makeJob({ job_id: 'high', state: 'queued', priority: 90 }),
      ],
      delayed: [makeJob({ job_id: 'soon', state: 'queued', available_at: '2026-12-04T12:00:20Z' })],
    })
    const store = useTasksStore()
    await store.start()
    expect(store.queued.map((j) => j.job_id)).toEqual(['high', 'low'])
    expect(store.delayed.map((j) => j.job_id)).toEqual(['soon'])

    await vi.advanceTimersByTimeAsync(30_000)
    // soon 的优先级是默认的 50，排在 high（90）和 low（10）之间
    expect(store.queued.map((j) => j.job_id)).toEqual(['high', 'soon', 'low'])
    expect(store.delayed).toEqual([])
  })

  it('暂停领取时排队的任务照样列出来：view=queue 只给此刻能领取的，暂停时是空的', async () => {
    serve({
      queue: [],
      queued: [
        makeJob({ job_id: 'old', state: 'queued', created_at: '2026-12-04T10:00:00Z' }),
        makeJob({ job_id: 'urgent', state: 'queued', priority: 90 }),
      ],
      waiting_retry: [
        makeJob({ job_id: 'later', state: 'waiting_retry', available_at: '2026-12-04T13:00:00Z' }),
      ],
    })
    system.health.mockResolvedValue(makeHealth({ queue_paused: true }))
    const store = useTasksStore()
    await store.loadBoard()

    const byState = net.jobs.mock.calls.find(([q]) => q.state?.includes('queued'))?.[0]
    expect(byState).toMatchObject({ view: 'created', limit: 50 })
    expect(store.queued.map((j) => j.job_id)).toEqual(['urgent', 'old'])
    expect(store.delayed.map((j) => j.job_id)).toEqual(['later'])
  })

  it('刚建的任务直接进排队，不等 30 秒的时钟；后端时钟快几秒也不算延后', async () => {
    serve({})
    const store = useTasksStore()
    await store.start()
    // 调度台的时钟停在 12:00:00；10 秒后新建两个任务，其中一个来自时钟快 5 秒的后端
    await vi.advanceTimersByTimeAsync(10_000)
    const fresh = (id: string, at: string) =>
      makeJob({ job_id: id, state: 'queued', created_at: at, updated_at: at, available_at: at })
    net.job.mockImplementation(async (id: string) =>
      id === 'new' ? fresh('new', '2026-12-04T12:00:10Z') : fresh('skewed', '2026-12-04T12:00:15Z'),
    )
    stream.emit([
      { event_type: 'job.created', job_id: 'new', payload: { revision: 1, state: 'queued' } },
      { event_type: 'job.created', job_id: 'skewed', payload: { revision: 1, state: 'queued' } },
    ])
    await vi.advanceTimersByTimeAsync(500)

    expect(store.queued.map((j) => j.job_id).sort()).toEqual(['new', 'skewed'])
    expect(store.delayed).toEqual([])
    store.stop()
  })

  it('启动时先订阅事件，再用列表里最小的 event_cursor 开始事件流', async () => {
    serve({ running: [makeJob()] }, { running: 42, failed: 40 })
    const store = useTasksStore()
    await store.start()
    expect(stream.subscribe).toHaveBeenCalledTimes(1)
    expect(stream.started).toEqual([40])
    expect(stream.resync).toHaveLength(1)
  })

  it('列表读失败时记下错误、不开事件流；再调一次 start 会重试', async () => {
    net.jobs.mockRejectedValue(new Error('boom'))
    const store = useTasksStore()
    await store.start()
    expect(store.error).toBeInstanceOf(Error)
    expect(stream.started).toEqual([])

    serve({})
    await store.start()
    expect(store.error).toBeNull()
    expect(stream.started).toEqual([null])
    expect(stream.subscribe).toHaveBeenCalledTimes(1)
  })

  it('事件按 revision 合并：只是进度变了不补读，状态变了补读详情和调度信息', async () => {
    serve({ running: [makeJob({ job_id: 'j', revision: 3 })] })
    net.job.mockResolvedValue(makeJob({ job_id: 'j', revision: 5, state: 'waiting_review' }))
    const store = useTasksStore()
    await store.start()

    const progress = { processed: 5, total: 10, unit: 'files' }
    stream.emit([
      {
        event_type: 'job.updated',
        job_id: 'j',
        payload: { revision: 4, state: 'running', progress },
      },
    ])
    expect(store.lanes.running[0].progress).toEqual(progress)
    expect(store.lanes.running[0].revision).toBe(4)
    await vi.advanceTimersByTimeAsync(3000)
    expect(net.job).not.toHaveBeenCalled()
    expect(system.health).toHaveBeenCalledTimes(1)

    stream.emit([
      { event_type: 'job.updated', job_id: 'j', payload: { revision: 2, state: 'failed' } },
    ])
    expect(store.lanes.running[0].state).toBe('running')

    stream.emit([
      { event_type: 'job.updated', job_id: 'j', payload: { revision: 5, state: 'waiting_review' } },
    ])
    expect(store.lanes.attention.map((j) => j.job_id)).toEqual(['j'])
    expect(store.lanes.running).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(3000)
    expect(net.job).toHaveBeenCalledWith('j')
    expect(system.health).toHaveBeenCalledTimes(2)
  })

  it('job.finished 和没见过的任务都补读详情；完成的任务移出调度台', async () => {
    serve({ running: [makeJob({ job_id: 'j', revision: 3 })] })
    net.job.mockImplementation(async (id: string) =>
      id === 'j'
        ? makeJob({
            job_id: 'j',
            revision: 6,
            state: 'succeeded',
            finished_at: '2026-12-04T11:59:00Z',
          })
        : makeJob({ job_id: id, revision: 1, state: 'running' }),
    )
    const store = useTasksStore()
    await store.start()

    stream.emit([
      { event_type: 'job.finished', job_id: 'j', payload: { revision: 6, state: 'succeeded' } },
      { event_type: 'job.created', job_id: 'new', payload: { revision: 1, state: 'running' } },
    ])
    await vi.advanceTimersByTimeAsync(1000)

    expect(net.job).toHaveBeenCalledWith('j')
    expect(net.job).toHaveBeenCalledWith('new')
    expect(store.lanes.running.map((j) => j.job_id)).toEqual(['new'])
    expect(store.findJob('j')).toBeUndefined()
    // 历史表据此刷新第一页
    expect(store.finishedTick).toBe(1)
  })

  it('自己取消排队中的任务：回执先记下版本，同一版本的结束事件被挡掉，也要刷新调度信息和历史表', async () => {
    const job = makeJob({ job_id: 'q', state: 'queued', revision: 3 })
    serve({ queue: [job] })
    net.send.mockResolvedValue({
      job_id: 'q',
      state: 'cancelled',
      attempt_no: 1,
      revision: 4,
      created: false,
    })
    net.job.mockResolvedValue(makeJob({ job_id: 'q', state: 'cancelled', revision: 4 }))
    const store = useTasksStore()
    await store.start()
    expect(system.health).toHaveBeenCalledTimes(1)

    await store.cancel(job)
    stream.emit([
      { event_type: 'job.finished', job_id: 'q', payload: { revision: 4, state: 'cancelled' } },
    ])
    await vi.advanceTimersByTimeAsync(3000)

    expect(store.findJob('q')).toBeUndefined()
    expect(store.finishedTick).toBe(1)
    expect(system.health).toHaveBeenCalledTimes(2)
    store.stop()
  })

  it('补读的详情比结束事件先到：事件被挡掉，历史表照样刷新', async () => {
    serve({ running: [makeJob({ job_id: 'j', revision: 3 })] })
    const store = useTasksStore()
    await store.start()
    net.job.mockResolvedValue(makeJob({ job_id: 'j', revision: 5, state: 'succeeded' }))
    stream.emit([
      { event_type: 'job.updated', job_id: 'j', payload: { revision: 4, state: 'reconciling' } },
    ])
    await vi.advanceTimersByTimeAsync(500)
    expect(store.findJob('j')).toBeUndefined()

    stream.emit([
      { event_type: 'job.finished', job_id: 'j', payload: { revision: 5, state: 'succeeded' } },
    ])
    await vi.advanceTimersByTimeAsync(3000)
    expect(store.finishedTick).toBe(1)
    store.stop()
  })

  it('重试不在调度台上的任务（从历史里打开的）：成功后也刷新调度信息', async () => {
    serve({})
    const store = useTasksStore()
    await store.start()
    const failed = makeJob({ job_id: 'old', state: 'failed', revision: 2 })
    net.send.mockResolvedValue({
      job_id: 'old',
      state: 'queued',
      attempt_no: 2,
      revision: 3,
      created: false,
    })
    net.job.mockResolvedValue(makeJob({ job_id: 'old', state: 'queued', revision: 3 }))

    await store.retry(failed)
    stream.emit([
      { event_type: 'job.updated', job_id: 'old', payload: { revision: 3, state: 'queued' } },
    ])
    await vi.advanceTimersByTimeAsync(3000)
    expect(store.queued.map((j) => j.job_id)).toEqual(['old'])
    expect(system.health).toHaveBeenCalledTimes(2)
    store.stop()
  })

  it('迟到的旧列表不会冲掉事件带来的新版本，也不会把已结束的任务拉回来', async () => {
    serve({
      running: [makeJob({ job_id: 'j', revision: 3 }), makeJob({ job_id: 'k', revision: 3 })],
    })
    net.job.mockResolvedValue(makeJob({ job_id: 'k', revision: 4, state: 'succeeded' }))
    const store = useTasksStore()
    await store.start()
    stream.emit([
      { event_type: 'job.updated', job_id: 'j', payload: { revision: 9, state: 'running' } },
      { event_type: 'job.finished', job_id: 'k', payload: { revision: 4, state: 'succeeded' } },
    ])

    await store.loadBoard()
    expect(store.findJob('j')?.revision).toBe(9)
    expect(store.findJob('k')).toBeUndefined()
  })

  it('重读列表期间由事件补进来的任务，不会被整表替换冲掉', async () => {
    serve({})
    const store = useTasksStore()
    await store.start()
    let release!: () => void
    const held = new Promise<void>((resolve) => (release = resolve))
    net.jobs.mockImplementation(async () => {
      await held
      return page([])
    })
    net.job.mockResolvedValue(makeJob({ job_id: 'new', revision: 1 }))

    const reload = store.loadBoard()
    stream.emit([
      { event_type: 'job.created', job_id: 'new', payload: { revision: 1, state: 'running' } },
    ])
    await vi.advanceTimersByTimeAsync(1000)
    expect(store.findJob('new')).toBeDefined()
    release()
    await reload
    expect(store.findJob('new')).toBeDefined()
  })

  it('一批里没见过的任务太多时改成重读整个调度台，不逐个补读', async () => {
    serve({})
    const store = useTasksStore()
    await store.start()
    net.jobs.mockClear()
    stream.emit(
      Array.from({ length: 30 }, (_, i) => ({
        event_type: 'job.created',
        job_id: `child_${i}`,
        payload: { revision: 1, state: 'queued' },
      })),
    )
    await vi.advanceTimersByTimeAsync(1000)
    expect(net.job).not.toHaveBeenCalled()
    expect(net.jobs).toHaveBeenCalledTimes(BOARD_QUERIES.length)
  })

  it('queue.updated 按 revision 更新暂停状态，旧的丢弃', async () => {
    serve({})
    const store = useTasksStore()
    await store.start()
    stream.emit([
      {
        event_type: 'queue.updated',
        payload: { queue_paused: true, scheduler_paused: false, revision: 8 },
      },
    ])
    expect(store.health?.queue_paused).toBe(true)
    expect(store.health?.queue_revision).toBe(8)
    stream.emit([
      {
        event_type: 'queue.updated',
        payload: { queue_paused: false, scheduler_paused: false, revision: 6 },
      },
    ])
    expect(store.health?.queue_paused).toBe(true)
  })

  it('事件游标过期时重读整个调度台并交回新游标', async () => {
    serve({ running: [makeJob()] }, { running: 7 })
    const store = useTasksStore()
    await store.start()
    net.jobs.mockClear()
    serve({ running: [makeJob()] }, { running: 99 })
    await expect(stream.resync[0]()).resolves.toBe(99)
    expect(net.jobs).toHaveBeenCalledTimes(BOARD_QUERIES.length)
  })

  it('取消：请求带幂等键和 expected_revision，成功后补读这个任务', async () => {
    const job = makeJob({ job_id: 'j', revision: 3 })
    serve({ running: [job] })
    const receipt = {
      job_id: 'j',
      state: 'cancel_requested',
      attempt_no: 1,
      revision: 4,
      created: true,
    }
    net.send.mockResolvedValue(receipt)
    net.job.mockResolvedValue(makeJob({ job_id: 'j', revision: 4, state: 'cancel_requested' }))
    const store = useTasksStore()
    await store.loadBoard()

    await expect(store.cancel(job)).resolves.toEqual(receipt)
    const intent = net.send.mock.calls[0][0]
    expect(intent.method).toBe('POST')
    expect(intent.path).toBe('/api/media/jobs/j/cancel')
    expect(intent.body).toEqual({ expected_revision: 3 })
    expect(intent.key).toMatch(/^[0-9a-f-]{36}$/)
    expect(net.job).toHaveBeenCalledWith('j')
    expect(store.findJob('j')?.state).toBe('cancel_requested')
  })

  it('上次结果未知时再点同一个动作沿用原意图（同一个键），成功后就不再沿用', async () => {
    const job = makeJob({ job_id: 'j', revision: 3 })
    serve({ running: [job] })
    net.send.mockImplementationOnce(async (intent: { state: string }) => {
      intent.state = 'unknown'
      throw new Error('outcome unknown')
    })
    net.send.mockImplementation(async (intent: { state: string }) => {
      intent.state = 'accepted'
      return { job_id: 'j', state: 'running', attempt_no: 1, revision: 3, created: false }
    })
    net.job.mockResolvedValue(job)
    const store = useTasksStore()
    await store.loadBoard()

    await expect(store.cancel(job)).rejects.toThrow()
    expect(store.intentFor('cancel', 'j')?.state).toBe('unknown')
    await store.cancel(job)
    await store.cancel(job)
    const keys = net.send.mock.calls.map(([intent]) => intent.key)
    expect(keys[1]).toBe(keys[0])
    expect(keys[2]).not.toBe(keys[0])
    expect(store.intentFor('cancel', 'j')).toBeUndefined()
  })

  it('结果未知的操作可以原样重发（同一个键和请求体），成功后补读任务', async () => {
    const job = makeJob({ job_id: 'j', revision: 3 })
    serve({ running: [job] })
    net.send.mockImplementationOnce(async (intent: { state: string }) => {
      intent.state = 'unknown'
      throw new Error('outcome unknown')
    })
    net.send.mockImplementation(async (intent: { state: string }) => {
      intent.state = 'accepted'
      return { job_id: 'j', state: 'cancel_requested', attempt_no: 1, revision: 4, created: false }
    })
    net.job.mockResolvedValue(makeJob({ job_id: 'j', revision: 4, state: 'cancel_requested' }))
    const store = useTasksStore()
    await store.loadBoard()
    await expect(store.cancel(job)).rejects.toThrow()

    await store.resendIntent('cancel', 'j')
    const [first, second] = net.send.mock.calls.map(([intent]) => intent)
    expect(second.key).toBe(first.key)
    expect(second.body).toEqual(first.body)
    expect(store.intentFor('cancel', 'j')).toBeUndefined()
    expect(store.findJob('j')?.state).toBe('cancel_requested')
  })

  it('标记已核对后忘掉结果未知的意图（含待核对列表），再点就换新键', async () => {
    const job = makeJob({ job_id: 'j', revision: 3 })
    serve({ running: [job] })
    net.send.mockImplementationOnce(async (intent: { state: string }) => {
      intent.state = 'unknown'
      throw new Error('outcome unknown')
    })
    net.job.mockResolvedValue(job)
    const store = useTasksStore()
    await store.loadBoard()
    await expect(store.cancel(job)).rejects.toThrow()
    const first = store.intentFor('cancel', 'j')
    pendingWrites.push({
      key: first!.key,
      method: 'POST',
      path: first!.path,
      body: first!.body,
      description: first!.description,
      sensitive: false,
      createdAt: Date.now(),
    })

    store.dismissIntent('cancel', 'j')
    expect(store.intentFor('cancel', 'j')).toBeUndefined()
    expect(pendingWrites.some((p) => p.key === first!.key)).toBe(false)
    net.send.mockResolvedValue({
      job_id: 'j',
      state: 'cancelled',
      attempt_no: 1,
      revision: 4,
      created: true,
    })
    await store.cancel(job)
    expect(net.send.mock.calls[1][0].key).not.toBe(first!.key)
  })

  it('重试、恢复、改优先级都带当前 revision；恢复带原因和可选的分析版本', async () => {
    const failed = makeJob({ job_id: 'f', state: 'failed', revision: 8 })
    const review = makeJob({ job_id: 'r', kind: 'library.analyze', state: 'waiting_review' })
    const queued = makeJob({ job_id: 'q', state: 'queued', revision: 2 })
    serve({ failed: [failed], waiting_review: [review], queue: [queued] })
    net.send.mockResolvedValue({
      job_id: 'x',
      state: 'queued',
      attempt_no: 2,
      revision: 9,
      created: true,
    })
    net.job.mockImplementation(async (id: string) => store.findJob(id))
    const store = useTasksStore()
    await store.loadBoard()

    await store.retry(failed)
    await store.resume(review, '已经人工核对', { analysis_id: 'an_1', revision: 3 })
    await store.setPriority(queued, 80)
    const sent = net.send.mock.calls.map(([intent]) => [intent.method, intent.path, intent.body])
    expect(sent).toEqual([
      ['POST', '/api/media/jobs/f/retry', { expected_revision: 8 }],
      [
        'POST',
        '/api/media/jobs/r/resume',
        {
          expected_revision: 1,
          reason: '已经人工核对',
          analysis_ref: { analysis_id: 'an_1', revision: 3 },
        },
      ],
      ['PATCH', '/api/media/jobs/q/priority', { expected_revision: 2, priority: 80 }],
    ])
  })

  it('重发投递：带回执自己的 revision，成功后补读调度台上的所属任务', async () => {
    serve({ running: [makeJob({ job_id: 'j' })] })
    net.send.mockResolvedValue({ event_id: 'dl_1', revision: 2, state: 'pending' })
    net.job.mockImplementation(async (id: string) => store.findJob(id))
    const store = useTasksStore()
    await store.loadBoard()

    await store.retryDelivery({ event_id: 'dl_1', revision: 1, job_id: 'j' }, '通知')
    const intent = net.send.mock.calls[0][0]
    expect(intent.path).toBe('/api/media/deliveries/dl_1/retry')
    expect(intent.body).toEqual({ expected_revision: 1 })
    expect(net.job).toHaveBeenCalledWith('j')
  })

  it('秒传任务的动作交给任务中心接口，带引擎给的版本串，做完重读秒传第一页', async () => {
    serve({})
    net.send.mockResolvedValue({
      engine: 'rapid',
      task_id: 'rapid_1',
      status: 'pending',
      error_code: null,
    })
    const store = useTasksStore()
    await store.loadBoard()
    net.enginePage.mockClear()

    await store.externalAction('rapid', makeRapidTask({ version: 'opaque-9' }), 'retry')
    const intent = net.send.mock.calls[0][0]
    expect(intent.path).toBe('/api/media/task-center/rapid/rapid_1/retry')
    expect(intent.body).toEqual({ expected_version: 'opaque-9' })
    expect(net.enginePage).toHaveBeenCalledWith('rapid', { limit: ENGINE_LIMIT })
  })

  it('秒传频道和进行中的去重扫描频道有推送时，防抖重读对应引擎第一页', async () => {
    serve({})
    serveEngines([makeRapidTask()], [makeDedupTask({ task_id: 'scan_1' })])
    const store = useTasksStore()
    await store.start()
    expect([...ws.channels.keys()].sort()).toEqual(['dedup.scan.scan_1', 'rapid.tasks'])

    net.enginePage.mockClear()
    ws.push('rapid.tasks')
    ws.push('rapid.tasks')
    ws.push('dedup.scan.scan_1')
    await vi.advanceTimersByTimeAsync(1500)
    expect(net.enginePage.mock.calls.map(([engine]) => engine).sort()).toEqual(['dedup', 'rapid'])

    serveEngines([makeRapidTask()], [finishedScan()])
    ws.push('dedup.scan.scan_1')
    await vi.advanceTimersByTimeAsync(1500)
    expect([...ws.channels.keys()]).toEqual(['rapid.tasks'])
  })

  it('事件流降级时每 2 秒补读进行中的任务，恢复后停', async () => {
    serve({
      running: [makeJob({ job_id: 'j' })],
      waiting_review: [makeJob({ job_id: 'r', state: 'waiting_review' })],
    })
    net.job.mockImplementation(async (id: string) => store.findJob(id))
    const store = useTasksStore()
    await store.start()

    stream.degrade(true)
    await vi.advanceTimersByTimeAsync(4000)
    expect(net.job.mock.calls.map(([id]) => id)).toEqual(['j', 'j'])

    stream.degrade(false)
    net.job.mockClear()
    await vi.advanceTimersByTimeAsync(6000)
    expect(net.job).not.toHaveBeenCalled()
  })

  it('暂停领取用 /health 的 queue_revision，成功后重读健康信息', async () => {
    serve({})
    system.queueIntent.mockImplementation((revision: number, patch: object) => ({
      revision,
      patch,
    }))
    system.send.mockResolvedValue({ queue_paused: true, scheduler_paused: false, revision: 8 })
    const store = useTasksStore()
    await store.loadBoard()
    await store.setQueue({ paused: true })
    expect(system.queueIntent).toHaveBeenCalledWith(7, { paused: true }, '暂停领取新任务')
    expect(system.health).toHaveBeenCalledTimes(2)
  })

  it('离开页面时退订事件流和推送频道，停掉事件流和定时器', async () => {
    serve({})
    serveEngines([makeRapidTask()], [makeDedupTask({ task_id: 'scan_1' })])
    const store = useTasksStore()
    await store.start()
    store.stop()
    expect(stream.handlers).toHaveLength(0)
    expect(stream.resync).toHaveLength(0)
    expect(stream.degraded).toHaveLength(0)
    expect(ws.channels.size).toBe(0)
    expect(stream.stop).toHaveBeenCalledTimes(1)
    expect(vi.getTimerCount()).toBe(0)
  })
})
