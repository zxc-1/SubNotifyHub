import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

// 受控的 mock WebSocket：手动驱动 open/message/close，记录 send 内容。
class MockWebSocket {
  static instances: MockWebSocket[] = []
  static OPEN = 1
  static CONNECTING = 0
  static CLOSED = 3
  static CLOSING = 2

  url: string
  readyState = 0
  sent: string[] = []
  onopen: (() => void) | null = null
  onmessage: ((e: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  onclose: (() => void) | null = null

  constructor(url: string) {
    this.url = url
    MockWebSocket.instances.push(this)
  }

  send(data: string): void {
    this.sent.push(data)
  }

  close(): void {
    this.readyState = MockWebSocket.CLOSED
    this.onclose?.()
  }

  // —— 测试驱动辅助 ——
  _open(): void {
    this.readyState = MockWebSocket.OPEN
    this.onopen?.()
  }

  _emit(obj: unknown): void {
    this.onmessage?.({ data: JSON.stringify(obj) })
  }

  _fail(): void {
    this.readyState = MockWebSocket.CLOSED
    this.onerror?.()
    this.onclose?.()
  }

  static last(): MockWebSocket {
    return MockWebSocket.instances[MockWebSocket.instances.length - 1]
  }

  static reset(): void {
    MockWebSocket.instances = []
  }
}

async function freshUseWebSocket() {
  vi.resetModules()
  const mod = await import('@/composables/useWebSocket')
  return mod.useWebSocket
}

describe('useWebSocket', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    MockWebSocket.reset()
    vi.stubGlobal('WebSocket', MockWebSocket as unknown as typeof WebSocket)
    vi.stubGlobal('window', { location: { protocol: 'http:', host: 'localhost:18001' } })
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('opens a connection and sends subscribe on first subscription', async () => {
    const useWebSocket = await freshUseWebSocket()
    const ws = useWebSocket()
    ws.subscribe('rapid.tasks', () => {})
    const sock = MockWebSocket.last()
    expect(sock.url).toBe('ws://localhost:18001/ws')
    sock._open()
    expect(sock.sent).toContain(JSON.stringify({ type: 'subscribe', channel: 'rapid.tasks' }))
    expect(ws.state.connected).toBe(true)
  })

  it('dispatches events to the matching channel handler', async () => {
    const useWebSocket = await freshUseWebSocket()
    const ws = useWebSocket()
    const received: unknown[] = []
    ws.subscribe('rapid.tasks', (evt) => received.push(evt))
    const sock = MockWebSocket.last()
    sock._open()
    sock._emit({
      channel: 'rapid.tasks',
      type: 'task.updated',
      data: { task: { task_id: 't1' } },
      ts: 1,
    })
    expect(received).toHaveLength(1)
    expect((received[0] as { data: { task: { task_id: string } } }).data.task.task_id).toBe('t1')
  })

  it('replies pong to server ping', async () => {
    const useWebSocket = await freshUseWebSocket()
    const ws = useWebSocket()
    ws.subscribe('rapid.tasks', () => {})
    const sock = MockWebSocket.last()
    sock._open()
    sock.sent.length = 0
    sock._emit({ type: 'ping' })
    expect(sock.sent).toContain(JSON.stringify({ type: 'pong' }))
  })

  it('reconnects with backoff and resubscribes after open', async () => {
    const useWebSocket = await freshUseWebSocket()
    const ws = useWebSocket()
    ws.subscribe('rapid.tasks', () => {})
    const first = MockWebSocket.last()
    first._open()
    first._fail()
    expect(ws.state.connected).toBe(false)
    // 第一次重连退避 1000ms
    vi.advanceTimersByTime(1000)
    const second = MockWebSocket.last()
    expect(second).not.toBe(first)
    second._open()
    // 重连后自动重新订阅
    expect(second.sent).toContain(JSON.stringify({ type: 'subscribe', channel: 'rapid.tasks' }))
  })

  it('flips degraded=true after 3 failed retries', async () => {
    const useWebSocket = await freshUseWebSocket()
    const ws = useWebSocket()
    ws.subscribe('rapid.tasks', () => {})
    // 初次连接失败 + 3 次重连失败
    MockWebSocket.last()._fail()
    for (let i = 0; i < 3; i++) {
      vi.advanceTimersByTime(60000)
      MockWebSocket.last()._fail()
    }
    expect(ws.state.degraded).toBe(true)
  })

  it('notifies degraded listeners when retry budget is exhausted', async () => {
    const useWebSocket = await freshUseWebSocket()
    const ws = useWebSocket()
    const listener = vi.fn()
    const off = ws.onDegradedChange(listener)
    ws.subscribe('rapid.tasks', () => {})

    MockWebSocket.last()._fail()
    for (let i = 0; i < 3; i++) {
      vi.advanceTimersByTime(60000)
      MockWebSocket.last()._fail()
    }

    expect(listener).toHaveBeenCalledWith(true)
    off()
  })

  it('closes the socket when the last handler unsubscribes', async () => {
    const useWebSocket = await freshUseWebSocket()
    const ws = useWebSocket()
    const off = ws.subscribe('rapid.tasks', () => {})
    const sock = MockWebSocket.last()
    sock._open()
    off()
    expect(sock.sent).toContain(JSON.stringify({ type: 'unsubscribe', channel: 'rapid.tasks' }))
    expect(sock.readyState).toBe(MockWebSocket.CLOSED)
  })

  it('keeps connection alive while other handlers remain', async () => {
    const useWebSocket = await freshUseWebSocket()
    const ws = useWebSocket()
    const offA = ws.subscribe('rapid.tasks', () => {})
    ws.subscribe('dedup.scan.t1', () => {})
    const sock = MockWebSocket.last()
    sock._open()
    offA()
    // 还有 dedup 订阅，连接不应关闭
    expect(sock.readyState).toBe(MockWebSocket.OPEN)
  })
})
