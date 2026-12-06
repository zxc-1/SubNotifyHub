import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { IDLE_TIMEOUT_MS, MediaEventStream, type MediaEvent } from '@/api/media/events'

interface FakeConnection {
  url: string
  signal: AbortSignal
  push: (text: string) => void
  close: () => void
}

function frame(id: number, type: string, extra: Partial<MediaEvent> = {}): string {
  const data = {
    event_id: id,
    event_type: type,
    created_at: new Date().toISOString(),
    payload: {},
    ...extra,
  }
  return `id: ${id}\nevent: ${type}\ndata: ${JSON.stringify(data)}\n\n`
}

function errorResponse(status: number, code: string): Response {
  return new Response(JSON.stringify({ success: false, error: { code, message: code } }), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

describe('MediaEventStream', () => {
  let connections: FakeConnection[]
  let rejections: Array<Response | Error>
  let fetchImpl: ReturnType<typeof vi.fn>

  beforeEach(() => {
    vi.useFakeTimers()
    connections = []
    rejections = []
    fetchImpl = vi.fn((url: string, init?: RequestInit) => {
      const next = rejections.shift()
      if (next instanceof Error) return Promise.reject(next)
      if (next) return Promise.resolve(next)
      const encoder = new TextEncoder()
      let controller!: ReadableStreamDefaultController<Uint8Array>
      const body = new ReadableStream<Uint8Array>({ start: (c) => void (controller = c) })
      const signal = init?.signal as AbortSignal
      signal.addEventListener('abort', () =>
        controller.error(new DOMException('aborted', 'AbortError')),
      )
      connections.push({
        url,
        signal,
        push: (text) => controller.enqueue(encoder.encode(text)),
        close: () => controller.close(),
      })
      return Promise.resolve(
        new Response(body, { status: 200, headers: { 'content-type': 'text/event-stream' } }),
      )
    })
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  function makeStream(extra: ConstructorParameters<typeof MediaEventStream>[0] = {}) {
    return new MediaEventStream({
      fetchImpl: fetchImpl as unknown as typeof fetch,
      schedule: (f) => f(),
      ...extra,
    })
  }

  it('从给定游标连接，按事件类型分发给订阅方', async () => {
    const stream = makeStream()
    const jobs = vi.fn()
    const queue = vi.fn()
    stream.subscribe({ types: ['job.updated'] }, jobs)
    stream.subscribe({ types: ['queue.updated'] }, queue)
    stream.start(5)
    await vi.advanceTimersByTimeAsync(0)

    expect(connections[0].url).toBe('/api/media/events?after_event_id=5')
    connections[0].push(frame(6, 'job.updated', { job_id: 'job_1' }) + frame(7, 'log.recorded'))
    await vi.advanceTimersByTimeAsync(0)

    expect(jobs).toHaveBeenCalledTimes(1)
    expect(jobs.mock.calls[0][0].map((e: MediaEvent) => e.event_id)).toEqual([6])
    expect(queue).not.toHaveBeenCalled()
    expect(stream.state.lastEventId).toBe(7)
    expect(stream.state.status).toBe('open')
  })

  it('按 job_id 过滤', async () => {
    const stream = makeStream()
    const handler = vi.fn()
    stream.subscribe({ jobId: 'job_2' }, handler)
    stream.start(1)
    await vi.advanceTimersByTimeAsync(0)
    connections[0].push(
      frame(2, 'job.updated', { job_id: 'job_1' }) + frame(3, 'job.updated', { job_id: 'job_2' }),
    )
    await vi.advanceTimersByTimeAsync(0)
    expect(handler.mock.calls[0][0].map((e: MediaEvent) => e.event_id)).toEqual([3])
  })

  it('连接断开后用最后一个 event_id 重连', async () => {
    const stream = makeStream()
    stream.start(10)
    await vi.advanceTimersByTimeAsync(0)
    connections[0].push(frame(11, 'job.updated'))
    await vi.advanceTimersByTimeAsync(0)
    connections[0].close()
    await vi.advanceTimersByTimeAsync(1_000)
    expect(connections[1].url).toBe('/api/media/events?after_event_id=11')
  })

  it('409 EVENT_CURSOR_EXPIRED：各订阅方重读列表，按它们给的最小游标重连', async () => {
    rejections.push(errorResponse(409, 'EVENT_CURSOR_EXPIRED'))
    const stream = makeStream()
    stream.onResync(async () => 120)
    stream.onResync(() => 100)
    stream.onResync(() => null)
    stream.start(3)
    await vi.advanceTimersByTimeAsync(0)
    expect(connections[0].url).toBe('/api/media/events?after_event_id=100')
  })

  it('401 交给全局登出，不再重连', async () => {
    rejections.push(errorResponse(401, 'UNAUTHORIZED'))
    const onUnauthorized = vi.fn()
    const stream = makeStream({ onUnauthorized })
    stream.start(1)
    await vi.advanceTimersByTimeAsync(60_000)
    expect(onUnauthorized).toHaveBeenCalledTimes(1)
    expect(fetchImpl).toHaveBeenCalledTimes(1)
    expect(stream.state.status).toBe('stopped')
  })

  it('503 通知能力表刷新并停下', async () => {
    rejections.push(errorResponse(503, 'MEDIA_WORKFLOWS_DISABLED'))
    const onUnavailable = vi.fn()
    const stream = makeStream({ onUnavailable })
    stream.start(1)
    await vi.advanceTimersByTimeAsync(60_000)
    expect(onUnavailable).toHaveBeenCalledWith('MEDIA_WORKFLOWS_DISABLED')
    expect(fetchImpl).toHaveBeenCalledTimes(1)
  })

  it('连续三次连不上进入降级，指数退避；再连上后恢复', async () => {
    rejections.push(
      new TypeError('fetch failed'),
      new TypeError('fetch failed'),
      new TypeError('fetch failed'),
    )
    const stream = makeStream()
    const degraded = vi.fn()
    stream.onDegraded(degraded)
    stream.start(1)
    await vi.advanceTimersByTimeAsync(0)
    expect(fetchImpl).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1_000)
    expect(fetchImpl).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(1_999)
    expect(fetchImpl).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(1)
    expect(fetchImpl).toHaveBeenCalledTimes(3)
    expect(stream.state.degraded).toBe(true)
    expect(degraded).toHaveBeenLastCalledWith(true)

    await vi.advanceTimersByTimeAsync(4_000)
    expect(fetchImpl).toHaveBeenCalledTimes(4)
    connections[0].push(': keepalive\n\n')
    await vi.advanceTimersByTimeAsync(0)
    expect(stream.state.degraded).toBe(false)
    expect(degraded).toHaveBeenLastCalledWith(false)
  })

  it('45 秒收不到任何字节就主动重连', async () => {
    const stream = makeStream()
    stream.start(1)
    await vi.advanceTimersByTimeAsync(0)
    connections[0].push(': keepalive\n\n')
    await vi.advanceTimersByTimeAsync(IDLE_TIMEOUT_MS - 1)
    expect(connections[0].signal.aborted).toBe(false)
    await vi.advanceTimersByTimeAsync(1)
    expect(connections[0].signal.aborted).toBe(true)
    await vi.advanceTimersByTimeAsync(1_000)
    expect(connections).toHaveLength(2)
  })

  it('没有游标时不带 after_event_id 连接，事件照收，不按本机时钟丢（B1：首连从当前末尾开始）', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    try {
      const stream = makeStream()
      const handler = vi.fn()
      stream.subscribe(null, handler)
      stream.start(null)
      await vi.advanceTimersByTimeAsync(0)
      expect(connections[0].url).toBe('/api/media/events')
      // 本机时钟比服务端快 10 秒：按 created_at 比本机时间会把刚发生的事件当成旧的
      const skewed = new Date(Date.now() - 10_000).toISOString()
      connections[0].push(frame(1, 'job.updated', { created_at: skewed }) + frame(2, 'job.updated'))
      await vi.advanceTimersByTimeAsync(0)
      expect(handler.mock.calls[0][0].map((e: MediaEvent) => e.event_id)).toEqual([1, 2])
      expect(stream.state.lastEventId).toBe(2)
      expect(warn).not.toHaveBeenCalled()
    } finally {
      warn.mockRestore()
    }
  })

  it('stop 之后不再重连', async () => {
    const stream = makeStream()
    stream.start(1)
    await vi.advanceTimersByTimeAsync(0)
    stream.stop()
    expect(connections[0].signal.aborted).toBe(true)
    await vi.advanceTimersByTimeAsync(60_000)
    expect(fetchImpl).toHaveBeenCalledTimes(1)
    expect(stream.state.status).toBe('stopped')
  })

  it('stopIfUnused：别的页面还订阅着就不关，最后一个退订后才关', async () => {
    const stream = makeStream()
    const offTasks = stream.subscribe({ types: ['job.updated'] }, () => {})
    const offSubs = stream.subscribe({ types: ['subscription.updated'] }, () => {})
    const offResync = stream.onResync(() => null)
    stream.start(1)
    await vi.advanceTimersByTimeAsync(0)
    offSubs()
    stream.stopIfUnused()
    expect(stream.state.status).toBe('open')
    expect(connections[0].signal.aborted).toBe(false)
    offTasks()
    stream.stopIfUnused()
    expect(stream.state.status).toBe('open')
    offResync()
    stream.stopIfUnused()
    expect(stream.state.status).toBe('stopped')
    expect(connections[0].signal.aborted).toBe(true)
  })
})
