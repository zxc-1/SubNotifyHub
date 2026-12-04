import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiClient } from '@/api/client'
import { ApiError } from '@/api/errors'
import { newIdempotencyKey } from '@/api/media/idempotency'
import {
  PENDING_STORAGE_KEY,
  WriteOutcomeUnknownError,
  createIntent,
  forgetPending,
  pendingWrites,
  restorePending,
  reviseIntent,
  sendIntent,
} from '@/api/media/request'

const UUID_V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/

function ok(data: unknown, status = 200): Response {
  return new Response(JSON.stringify({ success: true, data }), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

function headerOf(call: unknown[], name: string): string | null {
  return new Headers((call[1] as RequestInit).headers).get(name)
}

describe('newIdempotencyKey', () => {
  it('优先用 crypto.randomUUID', () => {
    expect(newIdempotencyKey()).toMatch(UUID_V4)
  })

  it('非安全上下文没有 randomUUID 时用 getRandomValues 拼出 UUID v4', () => {
    // randomUUID 在原型上；实例上放一个 undefined 遮住它，结束后删掉即恢复
    Object.defineProperty(globalThis.crypto, 'randomUUID', { value: undefined, configurable: true })
    try {
      expect(globalThis.crypto.randomUUID).toBeUndefined()
      const key = newIdempotencyKey()
      expect(key).toMatch(UUID_V4)
      expect(newIdempotencyKey()).not.toBe(key)
    } finally {
      delete (globalThis.crypto as { randomUUID?: unknown }).randomUUID
    }
    expect(typeof globalThis.crypto.randomUUID).toBe('function')
  })
})

describe('写请求意图', () => {
  const originalFetch = globalThis.fetch
  let fetchMock: ReturnType<typeof vi.fn>
  let api: ApiClient

  beforeEach(() => {
    fetchMock = vi.fn()
    globalThis.fetch = fetchMock as unknown as typeof fetch
    api = new ApiClient()
    sessionStorage.clear()
    for (const entry of [...pendingWrites]) forgetPending(entry.key)
  })

  afterEach(() => {
    globalThis.fetch = originalFetch
    vi.useRealTimers()
  })

  it('请求头带幂等键，切路由不取消，成功后状态为 accepted', async () => {
    // 假 fetch 要听 abort：不听的话请求被取消也照样返回成功，测不出切路由取消了写请求
    fetchMock.mockImplementationOnce(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((resolve, reject) => {
          const signal = init?.signal as AbortSignal
          signal.addEventListener('abort', () =>
            reject(new DOMException(String(signal.reason), 'AbortError')),
          )
          setTimeout(() => resolve(ok({ job_id: 'job_1', state: 'queued' }, 202)), 0)
        }),
    )
    const intent = createIntent({
      method: 'POST',
      path: '/api/media/jobs/job_1/cancel',
      body: { expected_revision: 3 },
      description: '取消任务',
    })
    expect(intent.key).toMatch(UUID_V4)

    const pending = sendIntent(api, intent)
    api.abortInflight('route-change')
    await expect(pending).resolves.toEqual({ job_id: 'job_1', state: 'queued' })

    expect(headerOf(fetchMock.mock.calls[0], 'Idempotency-Key')).toBe(intent.key)
    expect(intent.state).toBe('accepted')
    expect(pendingWrites).toHaveLength(0)
  })

  it('网络错误记为结果未知；再试一次用同一个键', async () => {
    fetchMock.mockRejectedValueOnce(new TypeError('fetch failed'))
    fetchMock.mockResolvedValueOnce(ok({ job_id: 'job_1' }, 202))
    const intent = createIntent({
      method: 'POST',
      path: '/api/media/jobs/job_1/retry',
      body: { expected_revision: 4 },
      description: '重试任务',
    })

    await expect(sendIntent(api, intent)).rejects.toBeInstanceOf(WriteOutcomeUnknownError)
    expect(intent.state).toBe('unknown')
    expect(pendingWrites.map((p) => p.key)).toEqual([intent.key])

    await expect(sendIntent(api, intent)).resolves.toEqual({ job_id: 'job_1' })
    expect(headerOf(fetchMock.mock.calls[1], 'Idempotency-Key')).toBe(intent.key)
    expect(pendingWrites).toHaveLength(0)
    expect(sessionStorage.getItem(PENDING_STORAGE_KEY)).toBe('[]')
  })

  it('超过 30 秒没响应记为结果未知，不自动重发', async () => {
    vi.useFakeTimers()
    fetchMock.mockImplementation(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          ;(init?.signal as AbortSignal).addEventListener('abort', () =>
            reject(new DOMException('aborted', 'AbortError')),
          )
        }),
    )
    const intent = createIntent({
      method: 'PATCH',
      path: '/api/media/queue',
      body: { expected_revision: 1, paused: true },
      description: '暂停领取',
    })
    const pending = sendIntent(api, intent)
    const assertion = expect(pending).rejects.toBeInstanceOf(WriteOutcomeUnknownError)
    await vi.advanceTimersByTimeAsync(29_999)
    expect(intent.state).toBe('sending')
    await vi.advanceTimersByTimeAsync(1)
    await assertion
    expect(intent.state).toBe('unknown')
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('请求内容变了就换新键，内容不变保留原键', () => {
    const intent = createIntent({
      method: 'PATCH',
      path: '/api/media/config',
      body: { expected_revision: 2, patch: { worker_concurrency: 2 } },
      description: '保存任务设置',
    })
    expect(reviseIntent(intent, { expected_revision: 2, patch: { worker_concurrency: 2 } })).toBe(
      intent,
    )
    const changed = reviseIntent(intent, { expected_revision: 3, patch: { worker_concurrency: 2 } })
    expect(changed.key).not.toBe(intent.key)
    expect(changed.body).toEqual({ expected_revision: 3, patch: { worker_concurrency: 2 } })
    expect(changed.state).toBe('idle')
  })

  it('业务错误记为 failed，原样抛出 ApiError，不进待核对列表', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          success: false,
          error: { code: 'REVISION_CONFLICT', message: '版本已变化', details: {} },
        }),
        { status: 409, headers: { 'content-type': 'application/json' } },
      ),
    )
    const intent = createIntent({
      method: 'POST',
      path: '/api/media/jobs/job_1/cancel',
      body: { expected_revision: 1 },
      description: '取消任务',
    })
    const error = await sendIntent(api, intent).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect((error as ApiError).code).toBe('REVISION_CONFLICT')
    expect(intent.state).toBe('failed')
    expect(pendingWrites).toHaveLength(0)
  })

  it('代理自己回的 5xx（没有错误码）记为结果未知；后端带错误码的 503 记为 failed', async () => {
    fetchMock.mockResolvedValueOnce(
      new Response('<html>bad gateway</html>', {
        status: 502,
        headers: { 'content-type': 'text/html' },
      }),
    )
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          success: false,
          error: { code: 'MEDIA_WORKFLOWS_DISABLED', message: '未启用', details: {} },
        }),
        { status: 503, headers: { 'content-type': 'application/json' } },
      ),
    )
    const viaProxy = createIntent({ method: 'POST', path: '/api/media/x', description: 'x' })
    const fromBackend = createIntent({ method: 'POST', path: '/api/media/y', description: 'y' })

    await expect(sendIntent(api, viaProxy)).rejects.toBeInstanceOf(WriteOutcomeUnknownError)
    await expect(sendIntent(api, fromBackend)).rejects.toBeInstanceOf(ApiError)
    expect(viaProxy.state).toBe('unknown')
    expect(fromBackend.state).toBe('failed')
  })

  it('结果未知时：普通请求连请求体一起记进 sessionStorage，敏感请求只记描述', async () => {
    fetchMock.mockRejectedValue(new TypeError('fetch failed'))
    const plain = createIntent({
      method: 'POST',
      path: '/api/media/jobs/job_1/cancel',
      body: { expected_revision: 1 },
      description: '取消任务',
    })
    const secret = createIntent({
      method: 'POST',
      path: '/api/media/subscriptions/s1/sources',
      body: { expected_revision: 1, url: 'https://115.com/s/abc', password: 'x' },
      description: '添加自选来源',
      sensitive: true,
    })
    await sendIntent(api, plain).catch(() => undefined)
    await sendIntent(api, secret).catch(() => undefined)

    const stored = JSON.parse(sessionStorage.getItem(PENDING_STORAGE_KEY) ?? '[]')
    expect(stored).toHaveLength(2)
    expect(stored[0]).toMatchObject({ key: plain.key, body: { expected_revision: 1 } })
    expect(stored[1]).toMatchObject({ key: secret.key, body: null, sensitive: true })
    expect(JSON.stringify(stored)).not.toContain('115.com')
  })

  it('刷新后从 sessionStorage 恢复待核对列表，超过 24 小时的丢弃', () => {
    const now = Date.now()
    sessionStorage.setItem(
      PENDING_STORAGE_KEY,
      JSON.stringify([
        {
          key: 'k-new',
          method: 'POST',
          path: '/a',
          body: {},
          description: '新',
          sensitive: false,
          createdAt: now - 1000,
        },
        {
          key: 'k-old',
          method: 'POST',
          path: '/b',
          body: {},
          description: '旧',
          sensitive: false,
          createdAt: now - 25 * 3600_000,
        },
      ]),
    )
    restorePending()
    expect(pendingWrites.map((p) => p.key)).toEqual(['k-new'])
  })
})
