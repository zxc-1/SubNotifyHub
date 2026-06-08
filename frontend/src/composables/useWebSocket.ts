// composables/useWebSocket.ts —— 全 app 共享的单例 WebSocket 连接
//
// 设计：
// - 单例连接：所有 feature 共用一条 /ws，按频道多路复用（subscribe/unsubscribe）。
// - 自动重连：指数退避；连续失败达阈值后置 state.degraded=true，调用方据此降级到轮询。
// - 心跳：响应服务端 {type:"ping"} 回 {type:"pong"}，并据此维持活跃。
// - cookie 同源自动携带：new WebSocket(同源 url) 会带上 session cookie，无需额外配置。
//
// 用法：
//   const ws = useWebSocket()
//   const off = ws.subscribe('rapid.tasks', (evt) => { ... })
//   // ...
//   off()  // 退订（最后一个退订时自动 unsubscribe 该频道）

import { reactive } from 'vue'

export interface WSEvent {
  channel: string
  type: string
  data: Record<string, unknown>
  ts: number
}

export type WSHandler = (evt: WSEvent) => void
export type WSDegradedHandler = (degraded: boolean) => void

export interface WSState {
  connected: boolean
  // 连续失败达上限：调用方应降级到轮询。恢复连接后自动置回 false。
  degraded: boolean
}

const MAX_RETRIES = 3
const RECONNECT_BASE_MS = 1000
const RECONNECT_MAX_MS = 30000

// ---- 模块级单例状态（全 app 共享一条连接） ----
let _ws: WebSocket | null = null
let _retries = 0
let _reconnectTimer: ReturnType<typeof setTimeout> | null = null
let _intentionalClose = false
// channel -> handler 集合
const _handlers = new Map<string, Set<WSHandler>>()
const _degradedHandlers = new Set<WSDegradedHandler>()
const _state = reactive<WSState>({ connected: false, degraded: false })

function _setDegraded(next: boolean): void {
  if (_state.degraded === next) return
  _state.degraded = next
  for (const handler of _degradedHandlers) {
    try {
      handler(next)
    } catch (err) {
      console.warn('ws degraded handler failed:', err)
    }
  }
}

function _wsUrl(): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${window.location.host}/ws`
}

function _send(payload: Record<string, unknown>): void {
  if (_ws != null && _ws.readyState === WebSocket.OPEN) {
    try {
      _ws.send(JSON.stringify(payload))
    } catch (err) {
      console.warn('ws send failed:', err)
    }
  }
}

function _resubscribeAll(): void {
  // 重连成功后，把本地所有频道重新订阅回服务端。
  for (const channel of _handlers.keys()) {
    _send({ type: 'subscribe', channel })
  }
}

function _dispatch(evt: WSEvent): void {
  const set = _handlers.get(evt.channel)
  if (set == null) return
  for (const handler of set) {
    try {
      handler(evt)
    } catch (err) {
      console.warn('ws handler failed:', err)
    }
  }
}

function _onMessage(raw: MessageEvent): void {
  let msg: Record<string, unknown>
  try {
    msg = JSON.parse(raw.data)
  } catch {
    return
  }
  // 服务端心跳：回 pong 维持活跃。
  if (msg.type === 'ping') {
    _send({ type: 'pong' })
    return
  }
  if (typeof msg.channel === 'string') {
    _dispatch(msg as unknown as WSEvent)
  }
}

function _scheduleReconnect(): void {
  if (_reconnectTimer != null) return
  if (_retries >= MAX_RETRIES) {
    // 达到上限：标记降级，停止重连，调用方切到轮询。
    _setDegraded(true)
    return
  }
  const delay = Math.min(RECONNECT_BASE_MS * 2 ** _retries, RECONNECT_MAX_MS)
  _retries++
  _reconnectTimer = setTimeout(() => {
    _reconnectTimer = null
    _connect()
  }, delay)
}

function _connect(): void {
  if (
    _ws != null &&
    (_ws.readyState === WebSocket.OPEN || _ws.readyState === WebSocket.CONNECTING)
  ) {
    return
  }
  if (_handlers.size === 0) return // 没有任何订阅时不维持连接

  _intentionalClose = false
  try {
    _ws = new WebSocket(_wsUrl())
  } catch (err) {
    console.warn('ws construct failed:', err)
    _scheduleReconnect()
    return
  }

  _ws.onopen = () => {
    _state.connected = true
    _setDegraded(false)
    _retries = 0
    _resubscribeAll()
  }
  _ws.onmessage = _onMessage
  _ws.onerror = () => {
    // onclose 紧随其后，重连逻辑在 onclose 统一处理。
  }
  _ws.onclose = () => {
    _state.connected = false
    _ws = null
    if (_intentionalClose) return
    if (_handlers.size > 0) _scheduleReconnect()
  }
}

function _disconnectIfIdle(): void {
  if (_handlers.size > 0) return
  _intentionalClose = true
  if (_reconnectTimer != null) {
    clearTimeout(_reconnectTimer)
    _reconnectTimer = null
  }
  if (_ws != null) {
    try {
      _ws.close()
    } catch {
      /* ignore */
    }
    _ws = null
  }
  _state.connected = false
}

export function useWebSocket() {
  function subscribe(channel: string, handler: WSHandler): () => void {
    let set = _handlers.get(channel)
    const isNewChannel = set == null
    if (set == null) {
      set = new Set()
      _handlers.set(channel, set)
    }
    set.add(handler)

    // 首次订阅该频道：确保连接已建立并向服务端发送订阅。
    if (_ws == null || _ws.readyState === WebSocket.CLOSED) {
      _connect()
    } else if (isNewChannel && _ws.readyState === WebSocket.OPEN) {
      _send({ type: 'subscribe', channel })
    }

    return () => unsubscribe(channel, handler)
  }

  function unsubscribe(channel: string, handler: WSHandler): void {
    const set = _handlers.get(channel)
    if (set == null) return
    set.delete(handler)
    if (set.size === 0) {
      _handlers.delete(channel)
      _send({ type: 'unsubscribe', channel })
      _disconnectIfIdle()
    }
  }

  function onDegradedChange(handler: WSDegradedHandler): () => void {
    _degradedHandlers.add(handler)
    return () => {
      _degradedHandlers.delete(handler)
    }
  }

  return {
    state: _state,
    subscribe,
    unsubscribe,
    onDegradedChange,
  }
}
