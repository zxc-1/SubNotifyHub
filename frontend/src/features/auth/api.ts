// features/auth/api.ts —— 管理后台 auth API
// /admin/login /admin/change-password /admin/reset-password 是站点根路径，不在
// /admin/api 之下；保持直接 fetch，独立带 CSRF 和 credentials: include。

import { ApiError } from '@/api/errors'

interface LoginResponse {
  ok?: boolean
  must_change_password?: boolean
}
interface ChangePasswordResponse {
  ok?: boolean
}
interface ResetPasswordResponse {
  ok?: boolean
  new_password?: string
}
interface SessionResponse {
  ok?: boolean
  user?: string | null
  must_change_password?: boolean
}

// 后端对所有响应统一包了 envelope：成功 {success:true,data:{...}}，失败 {success:false,error:{message}}。
function extractEnvelopeError(payload: unknown): string {
  if (typeof payload !== 'object' || payload === null) return ''
  const p = payload as { error?: { message?: string } | string; detail?: string }
  if (typeof p.error === 'object' && p.error?.message) return p.error.message
  if (typeof p.error === 'string') return p.error
  return p.detail ?? ''
}

async function postJson<T>(url: string, body: unknown): Promise<T> {
  const csrf = window.__APP_CONFIG__?.csrf
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (csrf) headers['X-CSRF-Token'] = csrf
  const res = await fetch(url, {
    method: 'POST',
    headers,
    body: JSON.stringify(body ?? {}),
    credentials: 'include',
  })
  let payload: unknown = null
  try {
    payload = await res.json()
  } catch {
    /* ignore parse errors */
  }
  if (!res.ok) {
    throw new ApiError(extractEnvelopeError(payload) || `HTTP ${res.status}`, res.status)
  }
  return unwrapEnvelope<T>(payload)
}

// auth 路由(/admin/login 等)不在 /admin/api 下、不走 ApiClient 自动解包，这里手动解包 envelope：
// 把 success 暴露为 ok，并把 data 字段提到顶层，否则 res.must_change_password / res.new_password 永远 undefined。
function unwrapEnvelope<T>(payload: unknown): T {
  if (
    typeof payload === 'object' &&
    payload !== null &&
    'success' in payload &&
    'data' in payload
  ) {
    const env = payload as { success?: boolean; data?: unknown }
    const data = typeof env.data === 'object' && env.data !== null ? env.data : {}
    return { ok: env.success === true, ...data } as T
  }
  return payload as T
}

async function getJson<T>(url: string): Promise<T> {
  const csrf = window.__APP_CONFIG__?.csrf
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (csrf) headers['X-CSRF-Token'] = csrf
  const res = await fetch(url, { method: 'GET', headers, credentials: 'include' })
  let payload: unknown = null
  try {
    payload = await res.json()
  } catch {
    /* ignore parse errors */
  }
  if (!res.ok) {
    throw new ApiError(extractEnvelopeError(payload) || `HTTP ${res.status}`, res.status)
  }
  return unwrapEnvelope<T>(payload)
}

export async function fetchDashboardHomePosters(): Promise<string[]> {
  const csrf = window.__APP_CONFIG__?.csrf
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (csrf) headers['X-CSRF-Token'] = csrf

  const res = await fetch('/admin/api/dashboard/home', {
    method: 'GET',
    headers,
    credentials: 'include',
  })
  if (!res.ok) throw new ApiError(`HTTP ${res.status}`, res.status)

  const json = await res.json()
  const raw =
    typeof json === 'object' &&
    json !== null &&
    'success' in json &&
    (json as { success?: unknown }).success === true
      ? (json as { data?: { poster_wall_urls?: unknown } }).data?.poster_wall_urls
      : undefined

  return Array.isArray(raw)
    ? raw.filter((url): url is string => typeof url === 'string' && url.length > 0)
    : []
}

export function useAuthApi() {
  return {
    login(input: { username: string; password: string }) {
      return postJson<LoginResponse>('/admin/login', input)
    },
    logout() {
      return fetch('/admin/logout', { method: 'GET', credentials: 'include' })
    },
    changePassword(input: { new_password: string; current_password?: string }) {
      return postJson<ChangePasswordResponse>('/admin/change-password', input)
    },
    resetPassword() {
      return postJson<ResetPasswordResponse>('/admin/reset-password', {})
    },
    // 启动时探活：读 httpOnly session cookie 恢复登录态（dev 下无 __APP_CONFIG__ 注入，靠这个）
    session() {
      return getJson<SessionResponse>('/admin/session')
    },
  }
}
