import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiClient } from '@/api/client'
import { ApiError, AbortError, NetworkError, TimeoutError, UnauthorizedError } from '@/api/errors'

function jsonResponse(body: unknown, status = 200, headers: HeadersInit = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json', ...headers },
  })
}

describe('ApiClient', () => {
  const originalFetch = globalThis.fetch
  let fetchMock: ReturnType<typeof vi.fn>

  beforeEach(() => {
    fetchMock = vi.fn()
    globalThis.fetch = fetchMock as unknown as typeof fetch
  })

  afterEach(() => {
    globalThis.fetch = originalFetch
    vi.useRealTimers()
  })

  it('GET 拼接 base + path + 查询串并返回 JSON', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ ok: true, items: [1, 2] }))
    const api = new ApiClient({ base: '/admin/api' })
    const data = await api.get<{ ok: boolean; items: number[] }>('/x', { a: 1, b: ['p', 'q'] })

    expect(data.ok).toBe(true)
    expect(data.items).toEqual([1, 2])
    const [calledUrl, init] = fetchMock.mock.calls[0]
    expect(calledUrl).toBe('/admin/api/x?a=1&b=p&b=q')
    expect((init as RequestInit).method).toBe('GET')
  })

  it('对 401 响应调用 onUnauthorized 并抛 UnauthorizedError', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: 'logged out' }, 401))
    const onUnauthorized = vi.fn()
    const api = new ApiClient({ onUnauthorized })

    await expect(api.get('/protected')).rejects.toBeInstanceOf(UnauthorizedError)
    expect(onUnauthorized).toHaveBeenCalledTimes(1)
  })

  it('对其他 4xx 响应抛 ApiError 并保留 status / message', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ message: '参数无效' }, 422))
    const api = new ApiClient()
    try {
      await api.post('/x', { a: 1 })
      throw new Error('should have thrown')
    } catch (e) {
      expect(e).toBeInstanceOf(ApiError)
      const err = e as ApiError
      expect(err.status).toBe(422)
      expect(err.message).toBe('参数无效')
    }
  })

  it('对非 2xx 的标准 error envelope 使用 error.message 而不是显示 [object Object]', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        {
          success: false,
          error: {
            code: 'HTTP_ERROR',
            message: 'Emby 不可达: ConnectError',
            details: { trace_id: 'trace-1' },
          },
          trace_id: 'trace-1',
        },
        502,
      ),
    )
    const api = new ApiClient()

    try {
      await api.post('/admin/api/config/test/emby', { url: 'http://emby:8096', key: 'k' })
      throw new Error('should have thrown')
    } catch (e) {
      expect(e).toBeInstanceOf(ApiError)
      const err = e as ApiError
      expect(err.status).toBe(502)
      expect(err.code).toBe('HTTP_ERROR')
      expect(err.message).toBe('Emby 不可达: ConnectError')
      expect(err.details).toEqual({ trace_id: 'trace-1' })
    }
  })

  it('网络异常包装为 NetworkError', async () => {
    fetchMock.mockRejectedValueOnce(new TypeError('fetch failed'))
    const api = new ApiClient()
    await expect(api.get('/x')).rejects.toBeInstanceOf(NetworkError)
  })

  it('超时抛 TimeoutError', async () => {
    fetchMock.mockImplementationOnce(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          ;(init?.signal as AbortSignal).addEventListener('abort', () =>
            reject(new DOMException('aborted', 'AbortError')),
          )
        }),
    )

    const api = new ApiClient({ timeoutMs: 5 })
    await expect(api.get('/slow')).rejects.toBeInstanceOf(TimeoutError)
  })

  it('带 signal 的请求不并到别人的在途请求上：刚取消的那条不能连累新请求', async () => {
    const ok = () =>
      new Response(JSON.stringify({ success: true, data: { n: 1 } }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    let calls = 0
    fetchMock.mockImplementation((_url: string, init?: RequestInit) => {
      calls += 1
      if (calls > 1) return Promise.resolve(ok())
      return new Promise<Response>((_resolve, reject) => {
        ;(init?.signal as AbortSignal).addEventListener('abort', () =>
          reject(new DOMException('aborted', 'AbortError')),
        )
      })
    })
    const api = new ApiClient()
    const first = new AbortController()
    const p1 = api.getEnvelope('/same', undefined, { cacheMs: 1000, signal: first.signal })
    first.abort()
    const p2 = api.getEnvelope('/same', undefined, {
      cacheMs: 1000,
      signal: new AbortController().signal,
    })
    await expect(p1).rejects.toBeInstanceOf(AbortError)
    await expect(p2).resolves.toMatchObject({ data: { n: 1 } })
    expect(calls).toBe(2)
  })

  it('abortInflight 取消所有未完成请求', async () => {
    const captured: AbortSignal[] = []
    fetchMock.mockImplementation(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          const signal = init?.signal as AbortSignal
          captured.push(signal)
          signal.addEventListener('abort', () =>
            reject(new DOMException(String(signal.reason), 'AbortError')),
          )
        }),
    )

    const api = new ApiClient()
    const p1 = api.get('/a')
    const p2 = api.get('/b')
    expect(captured).toHaveLength(2)
    expect(captured[0].aborted).toBe(false)

    api.abortInflight('test')

    expect(captured[0].aborted).toBe(true)
    expect(captured[1].aborted).toBe(true)
    await expect(p1).rejects.toBeInstanceOf(AbortError)
    await expect(p2).rejects.toBeInstanceOf(AbortError)
  })

  // 写操作在后端开始执行后就撤不回了：前端放弃只会丢掉结果，所以离开页面时不取消它
  it('keepOnLeave 的请求不受 abortInflight 影响，照常拿到结果', async () => {
    const pending: Array<{ signal: AbortSignal; resolve: (r: Response) => void }> = []
    fetchMock.mockImplementation(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((resolve, reject) => {
          const signal = init?.signal as AbortSignal
          pending.push({ signal, resolve })
          signal.addEventListener('abort', () =>
            reject(new DOMException(String(signal.reason), 'AbortError')),
          )
        }),
    )
    const api = new ApiClient()
    const read = api.get('/read')
    const write = api.post('/write', { a: 1 }, { keepOnLeave: true })

    api.abortInflight('route-change')

    await expect(read).rejects.toBeInstanceOf(AbortError)
    expect(pending[1]?.signal.aborted).toBe(false)
    pending[1]?.resolve(jsonResponse({ success: true, data: { saved: 1 } }))
    await expect(write).resolves.toEqual({ saved: 1 })
  })

  it('keepOnLeave 的请求仍然会超时，也仍然听调用方传入的 signal', async () => {
    fetchMock.mockImplementation(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          ;(init?.signal as AbortSignal).addEventListener('abort', () =>
            reject(new DOMException('aborted', 'AbortError')),
          )
        }),
    )
    const api = new ApiClient({ timeoutMs: 5 })
    await expect(api.post('/slow', {}, { keepOnLeave: true })).rejects.toBeInstanceOf(TimeoutError)

    const external = new AbortController()
    const p = new ApiClient().post('/stop', {}, { keepOnLeave: true, signal: external.signal })
    external.abort()
    await expect(p).rejects.toBeInstanceOf(AbortError)
  })

  it('GET 缓存命中时不再发起 fetch', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ v: 1 }))
    const api = new ApiClient()
    const first = await api.get<{ v: number }>('/x', undefined, { cacheMs: 5000 })
    const second = await api.get<{ v: number }>('/x', undefined, { cacheMs: 5000 })

    expect(first.v).toBe(1)
    expect(second.v).toBe(1)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('noCache 跳过缓存重新发起请求', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ v: 1 }))
      .mockResolvedValueOnce(jsonResponse({ v: 2 }))
    const api = new ApiClient()
    await api.get('/y', undefined, { cacheMs: 5000 })
    const next = await api.get<{ v: number }>('/y', undefined, { cacheMs: 5000, noCache: true })
    expect(next.v).toBe(2)
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it('getEnvelope 保留 envelope 元数据供 dashboard 消费', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        success: true,
        data: { media_total: 7 },
        timestamp: '2026-06-06T00:00:00Z',
        trace_id: 'trace-dashboard',
        partial: true,
        degraded_components: ['dashboard_health.state'],
      }),
    )
    const api = new ApiClient()

    const envelope = await api.getEnvelope<{ media_total: number }>('/dashboard/stats')

    expect(envelope.data?.media_total).toBe(7)
    expect(envelope.timestamp).toBe('2026-06-06T00:00:00Z')
    expect(envelope.trace_id).toBe('trace-dashboard')
    expect(envelope.partial).toBe(true)
    expect(envelope.degraded_components).toEqual(['dashboard_health.state'])
  })

  it('getEnvelope 并发相同请求去重为一次 fetch（in-flight coalescing）', async () => {
    let resolveFetch!: (r: Response) => void
    fetchMock.mockImplementationOnce(
      () =>
        new Promise<Response>((res) => {
          resolveFetch = res
        }),
    )
    const api = new ApiClient()

    // 两个消费者（如 dashboard store 与 GlobalBackground）在缓存写入前并发请求同一端点
    const p1 = api.getEnvelope<{ v: number }>('/dashboard/home', undefined, { cacheMs: 5000 })
    const p2 = api.getEnvelope<{ v: number }>('/dashboard/home', undefined, { cacheMs: 5000 })
    resolveFetch(jsonResponse({ success: true, data: { v: 1 } }))
    const [r1, r2] = await Promise.all([p1, p2])

    expect(r1.data).toEqual({ v: 1 })
    expect(r2.data).toEqual({ v: 1 })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('success=false envelope 抛 ApiError 并保留 details payload', async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        success: false,
        error: {
          code: 'QR_COOKIE_MISSING',
          message: '扫码完成但未获取到 Cookie',
          details: { payload: { status: 2, detail: 'missing cookie' } },
        },
      }),
    )
    const api = new ApiClient()

    try {
      await api.get('/qr')
      throw new Error('should have thrown')
    } catch (e) {
      expect(e).toBeInstanceOf(ApiError)
      const err = e as ApiError
      expect(err.code).toBe('QR_COOKIE_MISSING')
      expect(err.details).toEqual({ payload: { status: 2, detail: 'missing cookie' } })
    }
  })

  it('headers() 在每次请求时调用，CSRF 等动态值会被注入', async () => {
    fetchMock.mockImplementation(() => Promise.resolve(jsonResponse({ ok: true })))
    let token = 't1'
    const api = new ApiClient({ headers: () => ({ 'X-CSRF-Token': token }) })
    await api.get('/a')
    token = 't2'
    await api.get('/a', undefined, { noCache: true })

    const headers1 = new Headers((fetchMock.mock.calls[0][1] as RequestInit).headers)
    const headers2 = new Headers((fetchMock.mock.calls[1][1] as RequestInit).headers)
    expect(headers1.get('X-CSRF-Token')).toBe('t1')
    expect(headers2.get('X-CSRF-Token')).toBe('t2')
  })
})
