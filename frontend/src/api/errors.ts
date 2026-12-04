// api/errors.ts —— API 错误归一化

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly code?: string,
    public readonly details?: unknown,
    /** 错误响应 envelope 的 trace_id，排查问题时给用户复制 */
    public readonly traceId?: string,
    /** 429 等响应头 Retry-After 给的等待秒数；没有这个头时为 undefined */
    public readonly retryAfterSeconds?: number,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

export class UnauthorizedError extends ApiError {
  constructor(message = '未登录或登录已过期') {
    super(message, 401, 'UNAUTHORIZED')
    this.name = 'UnauthorizedError'
  }
}

export class NetworkError extends Error {
  constructor(
    message = '网络异常',
    public readonly cause?: unknown,
  ) {
    super(message)
    this.name = 'NetworkError'
  }
}

export class TimeoutError extends Error {
  constructor(message = '请求超时') {
    super(message)
    this.name = 'TimeoutError'
  }
}

export class AbortError extends Error {
  constructor(
    message = '请求已取消',
    public readonly reason?: string,
  ) {
    super(message)
    this.name = 'AbortError'
  }
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null
}

function text(v: unknown): string | undefined {
  return typeof v === 'string' && v ? v : undefined
}

function messageFromObject(v: unknown): string | undefined {
  if (!isRecord(v)) return undefined
  return text(v.message) ?? text(v.detail) ?? text(v.error)
}

export async function parseErrorResponse(res: Response): Promise<ApiError> {
  let body: unknown = null
  try {
    body = await res.json()
  } catch {
    /* not json */
  }
  const obj = isRecord(body) ? body : null
  const envelopeError = isRecord(obj?.error) ? obj.error : null
  const msg =
    text(envelopeError?.message) ??
    text(obj?.message) ??
    text(obj?.detail) ??
    text(obj?.error) ??
    messageFromObject(obj?.detail) ??
    res.statusText ??
    `HTTP ${res.status}`
  const code = text(envelopeError?.code)
  const details = envelopeError && 'details' in envelopeError ? envelopeError.details : body

  if (res.status === 401) return new UnauthorizedError(msg)
  return new ApiError(
    msg,
    res.status,
    code,
    details,
    text(obj?.trace_id),
    retryAfterSeconds(res.headers.get('retry-after')),
  )
}

/** Retry-After 可以是秒数，也可以是 HTTP 日期（RFC 9110 §10.2.3）；看不懂的当作没有 */
function retryAfterSeconds(raw: string | null): number | undefined {
  if (!raw) return undefined
  const value = raw.trim()
  if (/^\d+$/.test(value)) return Number(value)
  const at = Date.parse(value)
  return Number.isFinite(at) ? Math.max(1, Math.ceil((at - Date.now()) / 1000)) : undefined
}
