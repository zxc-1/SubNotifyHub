import type { Page, Route } from '@playwright/test'
import type { ConfigView, DeliveryView, JobView } from '../../src/types/media'
import { makeCapabilities, makeHealth, makeRapidTask, makeSummary } from '../fixtures/media/jobs'

// 原生媒体后端（/api/media/**）的 e2e 假后端：按状态和 view 过滤任务，记下所有写请求，
// 事件流每次连接把排着的帧一次发完。在 authAndMock 之后调用（后注册的路由优先）。
// 列表响应带 event_cursor，模拟后端 B2 落地后的行为。

export interface RecordedWrite {
  method: string
  path: string
  key: string | null
  body: unknown
}

export interface NativeMediaMock {
  jobs: Map<string, JobView>
  deliveries: DeliveryView[]
  config: ConfigView
  writes: RecordedWrite[]
  /** 下一次事件流连接要发的帧（发完清空） */
  events: string[]
  /** 返回 'abort' 时这次写请求按网络中断处理 */
  onWrite?: (write: RecordedWrite) => 'abort' | undefined
}

const TERMINAL = new Set(['succeeded', 'failed', 'partial_success', 'cancelled'])
const EVENT_CURSOR = 100

export function sseFrame(id: number, type: string, data: Record<string, unknown>): string {
  const payload = { event_id: id, event_type: type, created_at: new Date().toISOString(), ...data }
  return `id: ${id}\nevent: ${type}\ndata: ${JSON.stringify(payload)}\n\n`
}

export function defaultConfig(revision = 7): ConfigView {
  return {
    revision,
    secret_status: {},
    values: {
      worker_concurrency: 2,
      retry_max_attempts: 3,
      retry_delays_seconds: [10, 30, 120],
      jobs: {
        default_timeout_seconds: 3600,
        timeout_seconds_by_kind: { 'subscription.run': 3600, 'strm.generate': 10800 },
      },
      pan115: {
        delay_multiplier: 1,
        path_lookup_seconds: 0,
        rename_seconds: 0,
        delete_seconds: 0,
        file_operation_seconds: 0,
        share_save_seconds: 0,
        folder_create_seconds: 0,
        task_status_check_seconds: 0,
        transfer_wait_multiplier: 1,
        transfer_wait_max: 120,
      },
    },
  } as unknown as ConfigView
}

export async function mockNativeMedia(
  page: Page,
  init: {
    jobs?: JobView[]
    deliveries?: DeliveryView[]
    rapid?: ReturnType<typeof makeRapidTask>[]
  } = {},
): Promise<NativeMediaMock> {
  const mock: NativeMediaMock = {
    jobs: new Map((init.jobs ?? []).map((job) => [job.job_id, job])),
    deliveries: init.deliveries ?? [],
    config: defaultConfig(),
    writes: [],
    events: [],
  }
  const rapid = init.rapid ?? []
  const health = makeHealth()

  const reply = (route: Route, data: unknown, status = 200) =>
    route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify(
        status < 400 ? { success: true, data } : { success: false, error: data },
      ),
    })

  await page.route('**/api/media/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace(/^\/api\/media/, '')
    const method = request.method()

    if (method !== 'GET') {
      const write: RecordedWrite = {
        method,
        path,
        key: request.headers()['idempotency-key'] ?? null,
        body: request.postDataJSON(),
      }
      mock.writes.push(write)
      if (mock.onWrite?.(write) === 'abort') return route.abort('failed')
      return handleWrite(route, write)
    }

    if (path === '/capabilities') return reply(route, makeCapabilities())
    if (path === '/health') return reply(route, health)
    if (path === '/config') return reply(route, mock.config)
    if (path === '/events') {
      const body = mock.events.length > 0 ? mock.events.join('') : ': keepalive\n\n'
      mock.events = []
      return route.fulfill({ status: 200, headers: { 'content-type': 'text/event-stream' }, body })
    }
    if (path === '/jobs') return reply(route, { ...listJobs(url), event_cursor: EVENT_CURSOR })
    const events = path.match(/^\/jobs\/([^/]+)\/events$/)
    if (events) return reply(route, { items: [], next_cursor: null, total: null })
    const one = path.match(/^\/jobs\/([^/]+)$/)
    if (one) {
      const job = mock.jobs.get(decodeURIComponent(one[1]))
      return job
        ? reply(route, job)
        : reply(route, { code: 'NOT_FOUND', message: '任务不存在' }, 404)
    }
    const engine = path.match(/^\/task-center\/(rapid|dedup)$/)
    if (engine) return reply(route, makeSummary(rapid, [])[engine[1] as 'rapid' | 'dedup'])
    if (path === '/deliveries')
      return reply(route, { items: mock.deliveries, next_cursor: null, total: null })
    return reply(route, { code: 'NOT_FOUND', message: 'Not Found' }, 404)
  })

  function listJobs(url: URL) {
    const view = url.searchParams.get('view') ?? 'created'
    // 和后端一样，state 可以是逗号分隔的多个状态（B6）
    const states = url.searchParams.get('state')?.split(',') ?? null
    const inStates = (job: JobView) => !states || states.includes(job.state)
    const now = Date.now()
    const items = [...mock.jobs.values()].filter((job) => {
      if (view === 'history') return TERMINAL.has(job.state) && inStates(job)
      const waiting = job.state === 'queued' || job.state === 'waiting_retry'
      if (view === 'queue') return waiting && Date.parse(job.available_at) <= now
      if (view === 'delayed') return waiting && Date.parse(job.available_at) > now
      return inStates(job)
    })
    return { items, next_cursor: null, total: null }
  }

  function handleWrite(route: Route, write: RecordedWrite) {
    const action = write.path.match(/^\/jobs\/([^/]+)\/(cancel|retry|resume)$/)
    if (action) {
      const job = mock.jobs.get(decodeURIComponent(action[1]))
      if (!job) return reply(route, { code: 'NOT_FOUND', message: '任务不存在' }, 404)
      const state = action[2] === 'cancel' ? 'cancel_requested' : 'queued'
      const next = { ...job, state, revision: job.revision + 1, actions: { cancel: false } }
      mock.jobs.set(job.job_id, next)
      return reply(
        route,
        {
          job_id: job.job_id,
          state,
          attempt_no: job.attempt_no,
          revision: next.revision,
          created: true,
        },
        202,
      )
    }
    if (write.path === '/config') {
      const patch = (write.body as { patch: Record<string, unknown> }).patch
      mock.config = {
        ...mock.config,
        revision: mock.config.revision + 1,
        values: { ...mock.config.values, ...patch } as ConfigView['values'],
      }
      return reply(route, mock.config)
    }
    if (write.path === '/queue') {
      const body = write.body as { paused?: boolean; scheduler_paused?: boolean }
      if (body.paused !== undefined) health.queue_paused = body.paused
      if (body.scheduler_paused !== undefined) health.scheduler_paused = body.scheduler_paused
      health.queue_revision += 1
      return reply(route, {
        queue_paused: health.queue_paused,
        scheduler_paused: health.scheduler_paused,
        revision: health.queue_revision,
      })
    }
    return reply(route, {})
  }

  return mock
}
