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

function toQrPollPayload(result: Cloud115QrPoll | Cloud115QrPollEnvelope): Cloud115QrPoll {
  if (
    result &&
    typeof result === 'object' &&
    'success' in result &&
    typeof (result as { success?: unknown }).success === 'boolean'
  ) {
    const env = result as Cloud115QrPollEnvelope
    if (env.success === false) {
      const payload = env.error?.details?.payload
      return payload ?? { status: -1, detail: env.error?.message ?? '扫码状态异常' }
    }
    return env.data ?? {}
  }
  return result as Cloud115QrPoll
}

// ============ 业务类型 ============

export type ServiceId =
  | 'emby'
  | 'tmdb'
  | 'webhook'
  | 'notifier'
  | 'telegram'
  | 'cloud115'
  | 'rapid'
  | 'cd2'
  | 'forward'
  | 'hdhive'

export type ServiceStatus = 'idle' | 'loading' | 'ok' | 'warn' | 'err'
export type ServiceStateSource = 'manual' | 'auto' | 'edit'

export interface ServiceState {
  status: ServiceStatus
  latency_ms?: number
  message?: string
  ts?: number
  source?: ServiceStateSource
}

export interface ConfigSnapshot {
  config: Record<string, unknown>
  [key: string]: unknown
}

export interface SaveResult {
  flash?: { type?: string; message?: string }
  ignored_fields?: string[]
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

export interface MediaHelpTestInput {
  base?: string
  username?: string
  password?: string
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

// ============ 迁移 export/import ============

// AES-256-GCM 加密信封（口令加密时 payload 的形状）
export interface EncryptedEnvelope {
  alg: string
  kdf: string
  iters: number
  salt: string
  nonce: string
  ciphertext: string
  tag: string
}

// 明文导出信封
export interface PlainExportFile {
  meta: Record<string, unknown>
  config: Record<string, unknown>
}

export interface ExportResult {
  encrypted: boolean
  payload: PlainExportFile | EncryptedEnvelope
}

export interface ExportInput {
  include_secrets: boolean
  passphrase?: string
}

export interface ImportInput {
  file: PlainExportFile | EncryptedEnvelope | Record<string, unknown>
  passphrase?: string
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
      mediahelp(input?: MediaHelpTestInput) {
        if (input) return P<{ ok?: boolean; message?: string }>('/test/mediahelp', input)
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
      // 返回业务 payload；兼容 ApiClient 已解开的成功响应与 success=false 的 details.payload。
      async pollQrRaw(qid: string | number, qtoken: string): Promise<Cloud115QrPoll> {
        try {
          const result = await api.get<Cloud115QrPoll | Cloud115QrPollEnvelope>(
            `${PREFIX}/cloud115/qrcode/poll` + qs({ qid, qtoken }),
          )
          return toQrPollPayload(result)
        } catch (err) {
          if (err instanceof ApiError) {
            const payload = (err.details as { payload?: Cloud115QrPoll } | undefined)?.payload
            if (payload) return payload
          }
          throw err
        }
      },
      downpath() {
        return G<{ path?: string }>('/cloud115/downpath')
      },
      syncFromMediahelp() {
        return P<{ ok?: boolean; cookie?: string; account_name?: string; detail?: string }>(
          '/cloud115/sync-from-mediahelp',
          {},
        )
      },
    },
    hdhive: {
      runCheckin(input: { scope?: 'all' } | { username: string }) {
        return unwrap<HdhiveCheckinResult>(api.post('/admin/api/hdhive/checkin/run', input ?? {}))
      },
    },
    migration: {
      // 真实迁移导出：仅后端持有明文密钥，故走 POST。passphrase 存在时后端 AES-256-GCM 加密整个信封。
      export(input: ExportInput) {
        return P<ExportResult>('/export', {
          include_secrets: input.include_secrets,
          ...(input.passphrase ? { passphrase: input.passphrase } : {}),
        })
      },
      // 导入：明文信封或加密信封都由后端识别处理，加密信封需 passphrase 解密。直接落库热重载。
      import(input: ImportInput) {
        return P<SaveResult>('/import', {
          file: input.file,
          ...(input.passphrase ? { passphrase: input.passphrase } : {}),
        })
      },
    },
  }
}

export type ConfigApi = ReturnType<typeof useConfigApi>
