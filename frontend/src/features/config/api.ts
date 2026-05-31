// features/config/api.ts —— admin_config API 薄封装
// 后端：admin/routes_config.py + routes_cloud115.py + routes_hdhive.py
// 配置全量 envelope + 兼容 ok-shape

import { useApi } from '@/composables/useApi'
import { ApiError } from '@/api/errors'

const PREFIX = '/admin/api/config'

// ============ envelope ============

interface SuccessEnvelope<T> {
  success: true
  data: T
}
interface ErrorEnvelope {
  success: false
  error?: { code?: string; message?: string; details?: unknown }
}

function isEnvelope(raw: unknown): raw is SuccessEnvelope<unknown> | ErrorEnvelope {
  return (
    typeof raw === 'object' &&
    raw !== null &&
    'success' in raw &&
    typeof (raw as { success: unknown }).success === 'boolean'
  )
}

function unwrap<T>(raw: unknown): T {
  if (isEnvelope(raw)) {
    if (raw.success) return (raw as SuccessEnvelope<T>).data
    const err = (raw as ErrorEnvelope).error ?? {}
    throw new ApiError(err.message ?? '操作失败', 400, err.code, err.details)
  }
  // 兼容旧 ok-shape：{ ok: true, ... }
  if (typeof raw === 'object' && raw !== null && 'ok' in raw) {
    const obj = raw as { ok: boolean; [key: string]: unknown }
    if (obj.ok) {
      const { ok: _ok, ...rest } = obj
      return rest as T
    }
    throw new ApiError(
      String(obj.detail ?? obj.message ?? '操作失败'),
      400,
      typeof obj.code === 'string' ? obj.code : undefined,
    )
  }
  return raw as T
}

// ============ 业务类型 ============

export type ServiceId =
  | 'emby'
  | 'tmdb'
  | 'webhook'
  | 'notifier'
  | 'telegram'
  | 'cloud115'
  | 'forward'
  | 'hdhive'

export type ServiceStatus = 'idle' | 'loading' | 'ok' | 'warn' | 'err'

export interface ServiceState {
  status: ServiceStatus
  latency_ms?: number
  message?: string
  ts?: number
}

export interface ConfigSnapshot {
  config: Record<string, unknown>
  [key: string]: unknown
}

export interface SaveResult {
  flash?: { type?: string; message?: string }
  [key: string]: unknown
}

// Emby
export interface EmbyTestResult {
  server?: { server_name?: string; version?: string }
  [key: string]: unknown
}

// Telegram
export interface TelegramGetMe {
  bot?: { username?: string; first_name?: string }
  [key: string]: unknown
}

// Cloud115 QR
export interface Cloud115QrStart {
  qid: string | number
  qtoken: string
  channel?: string
  png_base64?: string
  image?: string
  expire_at?: number
  [key: string]: unknown
}

export interface Cloud115QrPoll {
  status?: number | string
  cookie?: string
  message?: string
  detail?: string
  [key: string]: unknown
}

// Cloud115 poll 的原始 envelope（保留 success/error 语义）
export interface Cloud115QrPollEnvelope {
  success?: boolean
  data?: Cloud115QrPoll
  error?: { code?: string; message?: string; details?: { payload?: Cloud115QrPoll } }
  [key: string]: unknown
}

// HDHive
export interface HdhiveCheckinResult {
  ok?: boolean
  results?: Array<{ username?: string; ok?: boolean; message?: string }>
  [key: string]: unknown
}

// ============ 主 API 工厂 ============

export function useConfigApi() {
  const api = useApi()

  function qs(params?: Record<string, unknown>): string {
    if (!params) return ''
    const sp = new URLSearchParams()
    for (const [k, v] of Object.entries(params)) {
      if (v === undefined || v === null || v === '') continue
      sp.set(k, String(v))
    }
    const s = sp.toString()
    return s ? `?${s}` : ''
  }

  const G = async <T>(path: string, params?: Record<string, unknown>): Promise<T> =>
    unwrap<T>(await api.get<unknown>(`${PREFIX}${path}` + qs(params)))
  const P = async <T>(path: string, body?: unknown, params?: Record<string, unknown>): Promise<T> =>
    unwrap<T>(await api.post<unknown>(`${PREFIX}${path}` + qs(params), body ?? {}))

  return {
    config: {
      load() {
        return G<ConfigSnapshot>('/get')
      },
      save(payload: Record<string, unknown>) {
        return P<SaveResult>('/save', payload)
      },
    },
    tests: {
      emby(input: { url: string; key: string }) {
        return P<EmbyTestResult>('/test/emby', input)
      },
      cloud115() {
        return G<{ ok?: boolean; message?: string }>('/test/cloud115')
      },
      mediahelp() {
        return G<{ ok?: boolean; message?: string }>('/test/mediahelp')
      },
      telegram(input?: { token?: string }) {
        return P<TelegramGetMe>('/test/telegram', input ?? {})
      },
      notifier() {
        return G<{ ok?: boolean; message?: string }>('/test/notifier')
      },
      webhook() {
        return G<{ ok?: boolean; message?: string }>('/test/webhook')
      },
    },
    cloud115: {
      startQr(app = 'web') {
        return P<Cloud115QrStart>('/cloud115/qrcode/start', { app })
      },
      pollQr(qid: string | number, qtoken: string) {
        return G<Cloud115QrPoll>('/cloud115/qrcode/poll', { qid, qtoken })
      },
      // 保留 envelope 形态：扫码 status=2 但 cookie 缺失的失败语义在 error.details.payload
      pollQrRaw(qid: string | number, qtoken: string): Promise<Cloud115QrPollEnvelope> {
        return api.get<Cloud115QrPollEnvelope>(
          `${PREFIX}/cloud115/qrcode/poll` + qs({ qid, qtoken }),
        )
      },
      downpath() {
        return G<{ path?: string }>('/cloud115/downpath')
      },
    },
    hdhive: {
      runCheckin(input: { scope?: 'all' } | { username: string }) {
        return unwrap<HdhiveCheckinResult>(
          api.post('/admin/api/hdhive/checkin/run', input ?? {}),
        )
      },
    },
  }
}

export type ConfigApi = ReturnType<typeof useConfigApi>
