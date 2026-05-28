// features/auth/api.ts —— 管理后台 auth API
// 后端 /admin/login /admin/change-password /admin/reset-password 是 root-relative
// 路径，不在 /admin/api 之下；故绕过 ApiClient（其 base 是 /admin/api），直接 fetch。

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
  let data: unknown = null
  try {
    data = await res.json()
  } catch {
    /* ignore parse errors */
  }
  if (!res.ok) {
    const detail =
      typeof data === 'object' && data !== null && 'detail' in data
        ? String((data as { detail?: string }).detail ?? '')
        : ''
    throw new ApiError(detail || `HTTP ${res.status}`, res.status)
  }
  return data as T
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
  }
}
