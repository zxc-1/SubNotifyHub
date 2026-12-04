// api/client.ts —— ApiClient 基类
// 职责：URL 拼接、JSON 序列化、错误归一化、超时、可选缓存、401 派发

import {
  AbortError,
  ApiError,
  NetworkError,
  TimeoutError,
  UnauthorizedError,
  parseErrorResponse,
} from './errors'
import { cacheGet, cacheSet, cacheKey, cacheTimestamp, cacheClear } from './cache'

export interface ApiClientOptions {
  base?: string
  headers?: () => HeadersInit
  timeoutMs?: number
  onUnauthorized?: () => void
}

export interface RequestOptions {
  signal?: AbortSignal
  /** 仅 GET 生效：> 0 启用缓存，单位 ms */
  cacheMs?: number
  /** 跳过缓存强制刷新 */
  noCache?: boolean
  headers?: HeadersInit
  timeoutMs?: number
  /**
   * 离开页面时不取消（abortInflight 跳过它）。用于保存、补发这类写操作：请求发出去后后端多半已在执行，
   * 前端放弃等待撤不回操作，只会丢掉结果、把可能成功的操作报成失败。超时和传入的 signal 照常生效。
   */
  keepOnLeave?: boolean
}

/** 受控上传选项：在标准超时/取消之外额外暴露上传进度回调。 */
export interface UploadRequestOptions {
  /** 上传进度回调：total 不可计算时为 null。 */
  onProgress?: (loaded: number, total: number | null) => void
  /** 外部取消信号；abort 时抛 AbortError。 */
  signal?: AbortSignal
  /** 上传专用超时（大文件建议远大于默认 15s）。 */
  timeoutMs?: number
}

export interface ApiEnvelopeError {
  code?: string
  message?: string
  details?: unknown
}

export interface ApiEnvelope<T = unknown> {
  success: boolean
  data?: T
  error?: ApiEnvelopeError | null
  timestamp?: string
  trace_id?: string
  partial?: boolean
  degraded_components?: string[]
  [key: string]: unknown
}

function joinUrl(base: string, path: string): string {
  if (/^https?:\/\//i.test(path)) return path
  if (!base) return path
  const b = base.replace(/\/+$/, '')
  const p = path.startsWith('/') ? path : `/${path}`
  return b + p
}

function appendQuery(url: string, params?: Record<string, unknown>): string {
  if (!params) return url
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null) continue
    if (Array.isArray(v)) v.forEach((x) => qs.append(k, String(x)))
    else qs.set(k, String(v))
  }
  const s = qs.toString()
  return s ? `${url}${url.includes('?') ? '&' : '?'}${s}` : url
}

export class ApiClient {
  private inflight = new Set<AbortController>()
  /** 并发去重：cacheMs 启用的 getEnvelope 按 key 复用未完成的 Promise，避免缓存写入前的重复网络请求。 */
  private inflightEnvelope = new Map<string, Promise<ApiEnvelope<unknown>>>()

  constructor(private opts: ApiClientOptions = {}) {}

  get base(): string {
    return this.opts.base ?? ''
  }

  /** Abort every still-pending request issued from this client. */
  abortInflight(reason: string = 'route-change'): void {
    for (const c of this.inflight) {
      try {
        c.abort(reason)
      } catch {
        /* ignore */
      }
    }
    this.inflight.clear()
  }

  async get<T = unknown>(
    path: string,
    params?: Record<string, unknown>,
    opts: RequestOptions = {},
  ): Promise<T> {
    const url = appendQuery(joinUrl(this.base, path), params)
    const key = cacheKey('GET', url)
    if (opts.cacheMs && !opts.noCache) {
      const hit = cacheGet<T>(key)
      if (hit !== undefined) return hit
    }
    const data = await this.request<T>('GET', url, undefined, opts)
    if (opts.cacheMs) cacheSet(key, data, opts.cacheMs)
    return data
  }

  async getEnvelope<T = unknown>(
    path: string,
    params?: Record<string, unknown>,
    opts: RequestOptions = {},
  ): Promise<ApiEnvelope<T>> {
    const url = appendQuery(joinUrl(this.base, path), params)
    const key = cacheKey('GET_ENVELOPE', url)
    const useCache = !!opts.cacheMs && !opts.noCache
    // 带 signal 的请求不互相并：别人取消自己的请求时，不能把正在等同一个 Promise 的这条一起带走
    const coalesce = useCache && !opts.signal
    if (useCache) {
      const hit = cacheGet<ApiEnvelope<T>>(key)
      if (hit !== undefined) return hit
    }
    if (coalesce) {
      const pending = this.inflightEnvelope.get(key)
      if (pending) return pending as Promise<ApiEnvelope<T>>
    }
    const exec = (async () => {
      const envelope = normalizeEnvelope<T>(await this.requestRaw('GET', url, undefined, opts))
      if (opts.cacheMs) cacheSet(key, envelope, opts.cacheMs)
      return envelope
    })()
    if (!coalesce) return exec
    this.inflightEnvelope.set(key, exec as Promise<ApiEnvelope<unknown>>)
    try {
      return await exec
    } finally {
      this.inflightEnvelope.delete(key)
    }
  }

  post<T = unknown>(path: string, body?: unknown, opts?: RequestOptions): Promise<T> {
    return this.request<T>('POST', joinUrl(this.base, path), body, opts)
  }

  put<T = unknown>(path: string, body?: unknown, opts?: RequestOptions): Promise<T> {
    return this.request<T>('PUT', joinUrl(this.base, path), body, opts)
  }

  patch<T = unknown>(path: string, body?: unknown, opts?: RequestOptions): Promise<T> {
    return this.request<T>('PATCH', joinUrl(this.base, path), body, opts)
  }

  del<T = unknown>(path: string, opts?: RequestOptions): Promise<T> {
    return this.request<T>('DELETE', joinUrl(this.base, path), undefined, opts)
  }

  clearCache(prefix?: string): void {
    cacheClear(prefix)
  }

  getCacheTimestamp(method: string, path: string, params?: Record<string, unknown>): number | null {
    const url = appendQuery(joinUrl(this.base, path), params)
    return cacheTimestamp(cacheKey(method, url))
  }

  private async request<T>(
    method: string,
    url: string,
    body: unknown,
    opts: RequestOptions = {},
  ): Promise<T> {
    return unwrapEnvelope<T>(await this.requestRaw(method, url, body, opts))
  }

  private async requestRaw(
    method: string,
    url: string,
    body: unknown,
    opts: RequestOptions = {},
  ): Promise<unknown> {
    const headers = new Headers(this.opts.headers?.() ?? {})
    if (opts.headers) new Headers(opts.headers).forEach((v, k) => headers.set(k, v))

    const init: RequestInit = { method, headers, credentials: 'same-origin' }
    if (body !== undefined && body !== null) {
      if (body instanceof FormData) {
        init.body = body
      } else {
        headers.set('Content-Type', 'application/json')
        init.body = JSON.stringify(body)
      }
    }
    if (!headers.has('Accept')) headers.set('Accept', 'application/json')

    const timeoutMs = opts.timeoutMs ?? this.opts.timeoutMs ?? 15000
    const controller = new AbortController()
    let timedOut = false
    if (!opts.keepOnLeave) this.inflight.add(controller)
    if (opts.signal) opts.signal.addEventListener('abort', () => controller.abort('external'))
    const timer = window.setTimeout(() => {
      timedOut = true
      controller.abort('timeout')
    }, timeoutMs)
    init.signal = controller.signal

    if (
      import.meta.env?.DEV &&
      (url.includes('/admin/api/admin/') || url.includes('/admin/admin/'))
    ) {
      window.clearTimeout(timer)
      this.inflight.delete(controller)
      throw new Error(`[ApiClient] suspicious double-prefix in URL: ${url}`)
    }

    let res: Response
    try {
      res = await fetch(url, init)
    } catch (err) {
      window.clearTimeout(timer)
      this.inflight.delete(controller)
      if (timedOut) throw new TimeoutError()
      if (controller.signal.aborted) {
        throw new AbortError('请求已取消', String(controller.signal.reason ?? ''))
      }
      throw new NetworkError('网络异常', err)
    }
    window.clearTimeout(timer)
    this.inflight.delete(controller)

    if (!res.ok) {
      const apiErr = await parseErrorResponse(res)
      if (apiErr.status === 401) this.opts.onUnauthorized?.()
      throw apiErr
    }

    if (res.status === 204) return undefined
    const ct = res.headers.get('content-type') ?? ''
    if (ct.includes('application/json')) {
      return await res.json()
    }
    return await res.text()
  }

  /**
   * 受控 XHR 上传（大文件专用）：fetch 无上传进度事件，故走 XMLHttpRequest。
   * 复用 ApiClient 的动态 headers（含 CSRF）、401 处理、envelope 解包与错误类型语义，
   * 额外暴露上传进度回调、长超时与 AbortSignal 取消。返回已 unwrap 的 data。
   */
  uploadFormWithProgress<T = unknown>(
    path: string,
    form: FormData,
    opts: UploadRequestOptions = {},
  ): Promise<T> {
    const url = joinUrl(this.base, path)
    const timeoutMs = opts.timeoutMs ?? this.opts.timeoutMs ?? 15000
    return new Promise<T>((resolve, reject) => {
      const xhr = new XMLHttpRequest()
      xhr.open('POST', url)
      xhr.withCredentials = true
      xhr.timeout = timeoutMs

      // 动态 headers（含 X-CSRF-Token）逐个注入；不手动设置 Content-Type，
      // 让浏览器为 FormData 自动带上 multipart boundary。
      const headers = new Headers(this.opts.headers?.() ?? {})
      headers.forEach((v, k) => {
        if (k.toLowerCase() === 'content-type') return
        xhr.setRequestHeader(k, v)
      })
      if (!headers.has('Accept')) xhr.setRequestHeader('Accept', 'application/json')

      if (opts.onProgress) {
        xhr.upload.onprogress = (e: ProgressEvent) => {
          opts.onProgress?.(e.loaded, e.lengthComputable ? e.total : null)
        }
      }

      const abortXhr = () => {
        try {
          xhr.abort()
        } catch {
          /* ignore */
        }
      }
      const cleanup = () => {
        opts.signal?.removeEventListener('abort', abortXhr)
      }

      xhr.onload = () => {
        cleanup()
        let parsed: unknown = null
        const raw = xhr.responseText
        const ct = xhr.getResponseHeader('content-type') ?? ''
        if (ct.includes('application/json') && raw) {
          try {
            parsed = JSON.parse(raw)
          } catch {
            parsed = null
          }
        } else {
          parsed = raw || null
        }

        if (xhr.status >= 200 && xhr.status < 300) {
          try {
            resolve(unwrapEnvelope<T>(parsed))
          } catch (e) {
            reject(e)
          }
          return
        }

        if (xhr.status === 401) this.opts.onUnauthorized?.()
        reject(errorFromXhr(xhr.status, parsed))
      }

      xhr.onerror = () => {
        cleanup()
        reject(new NetworkError('网络异常'))
      }
      xhr.ontimeout = () => {
        cleanup()
        reject(new TimeoutError())
      }
      xhr.onabort = () => {
        cleanup()
        reject(new AbortError('上传已取消', String(opts.signal?.reason ?? '')))
      }

      if (opts.signal) {
        if (opts.signal.aborted) {
          abortXhr()
          cleanup()
          reject(new AbortError('上传已取消', String(opts.signal.reason ?? '')))
          return
        }
        opts.signal.addEventListener('abort', abortXhr)
      }

      xhr.send(form)
    })
  }
}

function isEnvelope(raw: unknown): raw is ApiEnvelope<unknown> {
  return (
    typeof raw === 'object' &&
    raw !== null &&
    'success' in raw &&
    typeof (raw as { success: unknown }).success === 'boolean'
  )
}

function unwrapEnvelope<T>(raw: unknown): T {
  if (!isEnvelope(raw)) {
    return raw as T
  }
  if (raw.success) return raw.data as T
  const err = raw.error
  throw new ApiError(err?.message ?? '操作失败', 400, err?.code, err?.details)
}

function normalizeEnvelope<T>(raw: unknown): ApiEnvelope<T> {
  if (!isEnvelope(raw)) {
    return { success: true, data: raw as T, error: null }
  }
  if (!raw.success) {
    const err = raw.error
    throw new ApiError(err?.message ?? '操作失败', 400, err?.code, err?.details)
  }
  return raw as ApiEnvelope<T>
}

/** 从 XHR 非 2xx 响应构造归一化错误，复用 envelope error.code/message/details 语义。 */
function errorFromXhr(status: number, parsed: unknown): ApiError {
  const envelopeError =
    isEnvelope(parsed) && !parsed.success ? (parsed.error ?? null) : null
  const msg = envelopeError?.message ?? `HTTP ${status}`
  const code = envelopeError?.code
  const details = envelopeError && 'details' in envelopeError ? envelopeError.details : parsed
  if (status === 401) return new UnauthorizedError(msg)
  return new ApiError(msg, status, code, details)
}

export { ApiError, AbortError, NetworkError, TimeoutError } from './errors'
