// api/media/events.ts —— 原生媒体后端的实时事件流（GET /api/media/events，SSE）
//
// 每个浏览器标签页只开一条、不带过滤条件，各页在前端按类型和对象分发。
// - 握手失败按状态码分开处理：409 EVENT_CURSOR_EXPIRED 让各订阅方重读列表后从新游标接上；
//   401 交给全局登出；503 通知能力表刷新并停下；其他失败按 1、2、4…30 秒退避重连，连续 3 次进入降级。
// - 连上后 45 秒没收到任何字节（后端每 15 秒发一次心跳）就主动重连。
// - 没有游标时（后端 B1 之前首连会重放 7 天历史），丢弃连接前 5 秒以前发生的事件。
import { reactive } from 'vue'
import { SseParser, type SseMessage } from './sse'

export interface MediaEvent {
  event_id: number
  event_type: string
  level?: string
  job_id?: string | null
  subscription_id?: string | null
  created_at?: string
  payload?: Record<string, unknown>
  [key: string]: unknown
}

export interface EventFilter {
  types?: readonly string[]
  jobId?: string
  subscriptionId?: string
}

export type EventHandler = (events: MediaEvent[]) => void
/** 重读列表，返回列表响应里的 event_cursor；拿不到就返回 null */
export type ResyncHandler = () => Promise<number | null | undefined> | number | null | undefined
export type StreamStatus = 'idle' | 'connecting' | 'open' | 'retrying' | 'stopped'

export interface EventStreamOptions {
  url?: string
  fetchImpl?: typeof fetch
  /** 合并一批事件后再分发；默认 50 毫秒 */
  schedule?: (flush: () => void) => void
  onUnauthorized?: () => void
  onUnavailable?: (code: string | null) => void
}

export const IDLE_TIMEOUT_MS = 45_000
const BACKOFF_START_MS = 1_000
const BACKOFF_MAX_MS = 30_000
const DEGRADED_AFTER_FAILURES = 3
const NO_CURSOR_GRACE_MS = 5_000
const SHORT_LIVED_MS = 5_000

interface Subscriber {
  filter: EventFilter | null
  handler: EventHandler
}

export class MediaEventStream {
  readonly state = reactive({
    status: 'idle' as StreamStatus,
    degraded: false,
    lastEventId: null as number | null,
  })

  private opts: EventStreamOptions
  private readonly subscribers = new Set<Subscriber>()
  private readonly resyncHandlers = new Set<ResyncHandler>()
  private readonly degradedHandlers = new Set<(degraded: boolean) => void>()
  private controller: AbortController | null = null
  private retryTimer: ReturnType<typeof setTimeout> | null = null
  private idleTimer: ReturnType<typeof setTimeout> | null = null
  private generation = 0
  private failures = 0
  private retryBaseMs = BACKOFF_START_MS
  private cursor: number | null = null
  private dropBeforeMs: number | null = null
  private warnedNoCursor = false
  private queue: MediaEvent[] = []
  private flushScheduled = false

  constructor(opts: EventStreamOptions = {}) {
    this.opts = opts
  }

  configure(opts: Partial<EventStreamOptions>): void {
    this.opts = { ...this.opts, ...opts }
  }

  subscribe(filter: EventFilter | null, handler: EventHandler): () => void {
    const entry: Subscriber = { filter, handler }
    this.subscribers.add(entry)
    return () => this.subscribers.delete(entry)
  }

  onResync(handler: ResyncHandler): () => void {
    this.resyncHandlers.add(handler)
    return () => this.resyncHandlers.delete(handler)
  }

  onDegraded(handler: (degraded: boolean) => void): () => void {
    this.degradedHandlers.add(handler)
    return () => this.degradedHandlers.delete(handler)
  }

  /** 已经在连（或在等待重连）时不重复开；cursor 是列表响应里的 event_cursor。 */
  start(cursor: number | null): void {
    if (this.state.status !== 'idle' && this.state.status !== 'stopped') return
    this.cursor = cursor
    this.state.lastEventId = null
    this.failures = 0
    this.connect()
  }

  stop(): void {
    this.generation += 1
    this.clearTimers()
    this.controller?.abort('stopped')
    this.controller = null
    this.state.status = 'stopped'
  }

  private connect(): void {
    const generation = ++this.generation
    this.clearTimers()
    this.state.status = 'connecting'
    const cursor = this.state.lastEventId ?? this.cursor
    this.dropBeforeMs = cursor === null ? Date.now() - NO_CURSOR_GRACE_MS : null
    if (cursor === null && !this.warnedNoCursor) {
      this.warnedNoCursor = true
      console.warn('[media] 事件流没有起始游标，连接前发生的事件会被丢弃')
    }
    const base = this.opts.url ?? '/api/media/events'
    const url = cursor === null ? base : `${base}?after_event_id=${cursor}`
    const controller = new AbortController()
    this.controller = controller
    void this.run(generation, url, controller)
  }

  private async run(generation: number, url: string, controller: AbortController): Promise<void> {
    const fetchImpl = this.opts.fetchImpl ?? ((input, init) => fetch(input, init))
    const startedAt = Date.now()
    let chunks = 0
    try {
      const res = await fetchImpl(url, {
        headers: { Accept: 'text/event-stream' },
        credentials: 'same-origin',
        cache: 'no-store',
        signal: controller.signal,
      })
      if (generation !== this.generation) return
      if (!res.ok || !res.body) {
        await this.rejected(generation, res)
        return
      }
      this.state.status = 'open'
      this.armIdle(controller)
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      const parser = new SseParser()
      for (;;) {
        const { value, done } = await reader.read()
        if (generation !== this.generation) return
        if (done) break
        chunks += 1
        this.markHealthy()
        this.armIdle(controller)
        this.accept(parser.feed(decoder.decode(value, { stream: true })))
      }
    } catch (err) {
      if (generation !== this.generation) return
      if (!controller.signal.aborted) console.warn('[media] 事件流连接中断：', err)
    }
    if (generation !== this.generation) return
    const failed = chunks === 0 && Date.now() - startedAt < SHORT_LIVED_MS
    this.reconnectLater(failed)
  }

  private async rejected(generation: number, res: Response): Promise<void> {
    const code = await errorCode(res)
    if (generation !== this.generation) return
    if (res.status === 401) {
      this.halt()
      this.opts.onUnauthorized?.()
    } else if (res.status === 409 && code === 'EVENT_CURSOR_EXPIRED') {
      await this.resync(generation)
    } else if (res.status === 503) {
      this.halt()
      this.opts.onUnavailable?.(code)
    } else {
      this.reconnectLater(true)
    }
  }

  private async resync(generation: number): Promise<void> {
    this.state.lastEventId = null
    const cursors = await Promise.all(
      [...this.resyncHandlers].map(async (handler) => {
        try {
          return await handler()
        } catch (err) {
          console.warn('[media] 事件游标过期后重读列表失败：', err)
          return null
        }
      }),
    )
    if (generation !== this.generation) return
    const valid = cursors.filter((c): c is number => typeof c === 'number' && Number.isFinite(c))
    this.cursor = valid.length > 0 ? Math.min(...valid) : null
    this.connect()
  }

  private accept(messages: SseMessage[]): void {
    for (const message of messages) {
      if (message.retry !== undefined) this.retryBaseMs = Math.min(message.retry, BACKOFF_MAX_MS)
      if (message.id !== undefined && /^\d+$/.test(message.id))
        this.state.lastEventId = Number(message.id)
      if (!message.data) continue
      const event = parseEvent(message)
      if (!event) continue
      if (this.dropBeforeMs !== null && Date.parse(event.created_at ?? '') < this.dropBeforeMs)
        continue
      this.queue.push(event)
    }
    if (this.queue.length > 0 && !this.flushScheduled) {
      this.flushScheduled = true
      const schedule = this.opts.schedule ?? ((flush) => void setTimeout(flush, 50))
      schedule(() => this.flush())
    }
  }

  private flush(): void {
    this.flushScheduled = false
    const events = this.queue
    this.queue = []
    for (const { filter, handler } of this.subscribers) {
      const matched = filter ? events.filter((e) => matches(filter, e)) : events
      if (matched.length === 0) continue
      try {
        handler(matched)
      } catch (err) {
        console.error('[media] 事件处理出错：', err)
      }
    }
  }

  private reconnectLater(failed: boolean): void {
    if (failed) {
      this.failures += 1
      if (this.failures >= DEGRADED_AFTER_FAILURES) this.setDegraded(true)
    }
    const delay = failed
      ? Math.min(this.retryBaseMs * 2 ** (this.failures - 1), BACKOFF_MAX_MS)
      : this.retryBaseMs
    this.clearTimers()
    this.state.status = 'retrying'
    this.retryTimer = setTimeout(() => this.connect(), delay)
  }

  private markHealthy(): void {
    this.failures = 0
    this.setDegraded(false)
  }

  private setDegraded(degraded: boolean): void {
    if (this.state.degraded === degraded) return
    this.state.degraded = degraded
    for (const handler of this.degradedHandlers) handler(degraded)
  }

  private armIdle(controller: AbortController): void {
    if (this.idleTimer) clearTimeout(this.idleTimer)
    this.idleTimer = setTimeout(() => controller.abort('idle'), IDLE_TIMEOUT_MS)
  }

  private halt(): void {
    this.clearTimers()
    this.state.status = 'stopped'
  }

  private clearTimers(): void {
    if (this.retryTimer) clearTimeout(this.retryTimer)
    if (this.idleTimer) clearTimeout(this.idleTimer)
    this.retryTimer = null
    this.idleTimer = null
  }
}

function matches(filter: EventFilter, event: MediaEvent): boolean {
  if (filter.types && !filter.types.includes(event.event_type)) return false
  if (filter.jobId && event.job_id !== filter.jobId) return false
  if (filter.subscriptionId && event.subscription_id !== filter.subscriptionId) return false
  return true
}

function parseEvent(message: SseMessage): MediaEvent | null {
  try {
    const data = JSON.parse(message.data) as MediaEvent
    if (typeof data !== 'object' || data === null) return null
    if (!data.event_type) data.event_type = message.event
    return data
  } catch (err) {
    console.warn('[media] 事件内容不是 JSON，已跳过：', err)
    return null
  }
}

async function errorCode(res: Response): Promise<string | null> {
  try {
    const body = (await res.json()) as { error?: { code?: unknown } }
    return typeof body?.error?.code === 'string' ? body.error.code : null
  } catch {
    return null
  }
}

let shared: MediaEventStream | null = null

/** 全页面共用的一条事件流。 */
export function useMediaEvents(): MediaEventStream {
  shared ??= new MediaEventStream()
  return shared
}
