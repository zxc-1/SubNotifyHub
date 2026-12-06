// 原生卡片测试共用的假后端：按「方法 路径」分发，记下每次请求（方法、路径、查询参数、请求体、幂等键）。
// 路径不含查询参数；处理函数返回 Response，或抛出（模拟断网）。
import type { Mock } from 'vitest'

export interface Call {
  method: string
  path: string
  query: URLSearchParams
  body: unknown
  key: string | null
}

export type Handler = (call: Call) => Response | Promise<Response>

export function ok(data: unknown, status = 200): Response {
  return new Response(JSON.stringify({ success: true, data }), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

export function fail(code: string, message: string, status = 409, details?: unknown): Response {
  return new Response(JSON.stringify({ success: false, error: { code, message, details } }), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

/** 装上路由，返回记下的请求；没登记的路径回 404（和后端没有这个接口一样） */
export function routeFetch(fetchMock: Mock<typeof fetch>, routes: Record<string, Handler>): Call[] {
  const calls: Call[] = []
  fetchMock.mockImplementation(async (input, init) => {
    const url = new URL(String(input), 'http://localhost')
    const headers = new Headers(init?.headers)
    const raw = init?.body
    const call: Call = {
      method: (init?.method ?? 'GET').toUpperCase(),
      path: url.pathname,
      query: url.searchParams,
      body: typeof raw === 'string' ? JSON.parse(raw) : raw,
      key: headers.get('Idempotency-Key'),
    }
    calls.push(call)
    const handler = routes[`${call.method} ${call.path}`]
    if (!handler) return fail('NOT_FOUND', `no route ${call.method} ${call.path}`, 404)
    return handler(call)
  })
  return calls
}

/** 只看写请求（测试里断言发了什么） */
export const writes = (calls: Call[]) => calls.filter((c) => c.method !== 'GET')
