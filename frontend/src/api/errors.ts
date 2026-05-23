// api/errors.ts —— API 错误归一化

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly code?: string,
    public readonly details?: unknown,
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

export async function parseErrorResponse(res: Response): Promise<ApiError> {
  let body: unknown = null
  try {
    body = await res.json()
  } catch {
    /* not json */
  }
  const msg =
    (body as { message?: string; detail?: string; error?: string } | null)?.message ??
    (body as { detail?: string } | null)?.detail ??
    (body as { error?: string } | null)?.error ??
    res.statusText ??
    `HTTP ${res.status}`

  if (res.status === 401) return new UnauthorizedError(msg)
  return new ApiError(msg, res.status, undefined, body)
}
