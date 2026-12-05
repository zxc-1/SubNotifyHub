// api/media/sse.ts —— text/event-stream 增量解析（WHATWG HTML「Server-sent events」解析规则）
// 原生媒体事件流用 fetch 读而不是 EventSource：EventSource 拿不到握手失败时的状态码和响应体，
// 分不出 409 EVENT_CURSOR_EXPIRED、401 和 503。fetch 读到的字节可能在任意位置被切开，这里负责拼回整帧。

export interface SseMessage {
  id?: string
  event: string
  data: string
  retry?: number
}

export class SseParser {
  private buffer = ''
  /** 上一块以 \r 结尾时，下一块开头的 \n 属于同一个 CRLF，要跳过 */
  private skipLeadingLf = false
  private data: string[] = []
  private event = ''
  private id: string | undefined
  private retry: number | undefined
  private hasField = false

  feed(chunk: string): SseMessage[] {
    let text = chunk
    if (this.skipLeadingLf && text.startsWith('\n')) text = text.slice(1)
    this.skipLeadingLf = false
    this.buffer += text

    const messages: SseMessage[] = []
    let start = 0
    for (let i = 0; i < this.buffer.length; i += 1) {
      const ch = this.buffer[i]
      if (ch !== '\n' && ch !== '\r') continue
      const line = this.buffer.slice(start, i)
      if (ch === '\r') {
        if (i + 1 < this.buffer.length) {
          if (this.buffer[i + 1] === '\n') i += 1
        } else {
          this.skipLeadingLf = true
        }
      }
      start = i + 1
      const message = this.line(line)
      if (message) messages.push(message)
    }
    this.buffer = this.buffer.slice(start)
    return messages
  }

  private line(line: string): SseMessage | null {
    if (line === '') return this.dispatch()
    if (line.startsWith(':')) return null
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    let value = colon === -1 ? '' : line.slice(colon + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    switch (field) {
      case 'data':
        this.data.push(value)
        this.hasField = true
        break
      case 'event':
        this.event = value
        break
      case 'id':
        if (!value.includes('\u0000')) {
          this.id = value
          this.hasField = true
        }
        break
      case 'retry':
        if (/^\d+$/.test(value)) {
          this.retry = Number(value)
          this.hasField = true
        }
        break
    }
    return null
  }

  private dispatch(): SseMessage | null {
    const message: SseMessage | null = this.hasField
      ? { event: this.event || 'message', data: this.data.join('\n') }
      : null
    if (message && this.id !== undefined) message.id = this.id
    if (message && this.retry !== undefined) message.retry = this.retry
    this.data = []
    this.event = ''
    this.id = undefined
    this.retry = undefined
    this.hasField = false
    return message
  }
}
