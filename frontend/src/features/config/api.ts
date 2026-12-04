// features/config/api.ts —— admin_config API 薄封装
// 后端：admin/routes_config.py + routes_cloud115.py + routes_hdhive.py
// 配置全量 envelope + 兼容 ok-shape

import { useApi } from '@/composables/useApi'
import type { RequestOptions } from '@/api/client'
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

function withQrDetail(payload: Cloud115QrPoll, message: string | undefined): Cloud115QrPoll {
  if (payload.detail || payload.message || !message) return payload
  return { ...payload, detail: message }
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
      if (payload) return withQrDetail(payload, env.error?.message)
      return { status: -1, detail: env.error?.message ?? '扫码状态异常' }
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

// 测试成功时记下的结构化事实（服务器名、版本、Bot 身份等），和状态一起持久化，
// 刷新页面后概览卡仍能显示上次测试的结果。只允许标量值。
export type ServiceFacts = Record<string, string | number | boolean | null>

export interface ServiceState {
  status: ServiceStatus
  latency_ms?: number
  message?: string
  ts?: number
  source?: ServiceStateSource
  facts?: ServiceFacts
}

// .env 里解不开的密文（services/admin_config/usecases.py _unreadable_secrets）：只有键名和原因，没有值。
// 不在配置页上的键（如自动刷新的 Token）group / field 为 null。
export interface UnreadableSecret {
  env_key: string
  group: string | null
  field: string | null
  reason: string
}

export interface ConfigSnapshot {
  config: Record<string, unknown>
  unreadable_secrets?: UnreadableSecret[]
  [key: string]: unknown
}

// 通知死信（admin/routes_deadletter.py）。replay：webhook / content 放回通知队列重新发；aggregate 直接发；
// none 没有可补发的内容，只能标记已处理。maybe_delivered：送达不明，可能已经到了，补发前先去 TG 核对。
export interface DeadletterItem {
  id: string
  ts: number
  reason: string
  reason_text: string
  maybe_delivered: boolean
  title: string
  attempts: number
  error: string
  replay: 'webhook' | 'content' | 'aggregate' | 'none'
  // 前面的部分已经发出去了，记录里只剩没确认送达的部分；补发只发剩下的
  partial_sent?: boolean
  handled: {
    action: 'resent' | 'requeued' | 'dismissed' | 'partially_resent'
    user: string
    at: number
  } | null
}

export interface DeadletterList {
  items: DeadletterItem[]
  pending: number
  truncated: boolean
}

// 反向代理没配可信时的观察（core/webhook_security.py get_proxy_header_hint）：只读，不能保存。
// GET 配置时在 config.settings.webhook_proxy_hint 返回，按当前配置重算，配好后变成 null。
export interface WebhookProxyHint {
  peer: string
  header: string
  seen_at: string
  reason: 'trust_disabled' | 'peer_not_trusted'
}

// services/admin_config/usecases.py AdminConfigSaveResult.to_response()
export interface SaveResult {
  flash?: { title?: string; body?: string }
  // 保存成功、但要重启服务才生效的环境变量名（按字段登记表的 restart_required）
  restart_required_keys?: string[]
  ignored_fields?: string[]
  [key: string]: unknown
}

// Emby（admin/routes_config.py test_emby_connection）
export interface EmbyTestResult {
  server?: { server_name?: string; version?: string; id?: string }
  [key: string]: unknown
}

// Telegram（getMe 结果已被路由拍平到顶层）
export interface TelegramGetMe {
  username?: string
  first_name?: string
  id?: number | string
  can_join_groups?: boolean
  supports_inline_queries?: boolean
  [key: string]: unknown
}

// 115 Cookie 检查（services/cloud115/usecases.py _test_cookie_probe）
export interface Cloud115TestResult {
  uid?: string
  downpath_count?: number
  selected?: { name?: string; file_id?: string | number } | null
  [key: string]: unknown
}

// 通知器自检（admin/routes_config.py config_test_notifier）
export interface NotifierTestResult {
  configured_types?: string[]
  available_types?: string[]
  queue_capacity?: number
  concurrency?: number
  dry_run?: boolean
  parallel?: boolean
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

// HDHive（admin/routes_hdhive.py；kind 见 tg_bot/features/hdhive/checkin.py）
export interface HdhiveCheckinItem {
  username?: string
  ok?: boolean
  kind?: string
  message?: string
  description?: string
  points?: number | null
  ts?: string
  [key: string]: unknown
}

export interface HdhiveCheckinResult {
  ok?: boolean
  results?: HdhiveCheckinItem[]
  [key: string]: unknown
}

// 「全部签到」后台任务（admin/routes_hdhive.py _CheckinJob.snapshot）。
// waiting：排在刚开始的定时签到后面；interrupted：服务重启前没跑完（进度存在后端 KV 里）。
export interface HdhiveCheckinJob {
  id: string
  status: 'running' | 'waiting' | 'done' | 'failed' | 'interrupted'
  started_at: string
  finished_at: string
  total: number
  done: number
  results: HdhiveCheckinItem[]
  detail: string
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

// ApiClient 默认 15 秒放弃；下面这些接口在后端可能要等更久，按后端最坏耗时放宽，免得把成功判成失败。
export const CONFIG_TIMEOUTS = {
  // /test/emby 先后请求 /Users 和 /System/Info/Public，各 12 秒（admin/routes_config.py）
  emby: 30_000,
  // /test/cloud115 用 CLOUD115_API_TIMEOUT_SEC，默认 30 秒
  cloud115: 35_000,
  // /test/mediahelp 没有 Token 时先登录，再请求订阅列表（15 秒）
  mediahelp: 35_000,
  // HDHive 单个账号要登录、找动作 ID、签到，每步 20 秒左右，失败还会重试
  hdhiveAccount: 120_000,
  // 补发合并通知要下载封面、传图、分段发，后端最多等 100 秒（services/deadletter/usecases.py _RESEND_TIMEOUT_SEC）
  deadletterReplay: 120_000,
} as const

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

  const G = async <T>(
    path: string,
    params?: Record<string, unknown>,
    opts?: RequestOptions,
  ): Promise<T> =>
    unwrap<T>(await api.get<unknown>(`${PREFIX}${path}` + qs(params), undefined, opts))
  const P = async <T>(
    path: string,
    body?: unknown,
    params?: Record<string, unknown>,
    opts?: RequestOptions,
  ): Promise<T> =>
    unwrap<T>(await api.post<unknown>(`${PREFIX}${path}` + qs(params), body ?? {}, opts))

  return {
    config: {
      load() {
        return G<ConfigSnapshot>('/get')
      },
      // 写操作都带 keepOnLeave：离开配置页也等到后端的结果（见 RequestOptions.keepOnLeave）
      save(payload: Record<string, unknown>) {
        return P<SaveResult>('/save', payload, undefined, { keepOnLeave: true })
      },
    },
    tests: {
      emby(input: { url: string; key: string }) {
        return P<EmbyTestResult>('/test/emby', input, undefined, {
          timeoutMs: CONFIG_TIMEOUTS.emby,
        })
      },
      // key 传空串时后端用已保存的 Key（表单里是脱敏值时）
      tmdb(input: { key: string }) {
        return P<{ message?: string }>('/test/tmdb', input)
      },
      cloud115() {
        return G<Cloud115TestResult>('/test/cloud115', undefined, {
          timeoutMs: CONFIG_TIMEOUTS.cloud115,
        })
      },
      mediahelp(input?: MediaHelpTestInput) {
        const opts = { timeoutMs: CONFIG_TIMEOUTS.mediahelp }
        if (input)
          return P<{ ok?: boolean; message?: string }>('/test/mediahelp', input, undefined, opts)
        return G<{ ok?: boolean; message?: string }>('/test/mediahelp', undefined, opts)
      },
      telegram(input?: { token?: string }) {
        return P<TelegramGetMe>('/test/telegram', input ?? {})
      },
      notifier() {
        return G<NotifierTestResult>('/test/notifier')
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
      // 后端 {ok:false, status, detail} 经信封中间件后，detail 被挪到 error.message，
      // payload 里只剩 status，所以这里把 message 补回 detail，弹窗才能显示真实原因。
      async pollQrRaw(qid: string | number, qtoken: string): Promise<Cloud115QrPoll> {
        try {
          const result = await api.get<Cloud115QrPoll | Cloud115QrPollEnvelope>(
            `${PREFIX}/cloud115/qrcode/poll` + qs({ qid, qtoken }),
          )
          return toQrPollPayload(result)
        } catch (err) {
          if (err instanceof ApiError) {
            const payload = (err.details as { payload?: Cloud115QrPoll } | undefined)?.payload
            if (payload) return withQrDetail(payload, err.message)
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
      // 单账号签到同步返回结果；另一轮签到没结束时后端回 409
      async runCheckin(input: { username: string }) {
        return unwrap<HdhiveCheckinResult>(
          await api.post('/admin/api/hdhive/checkin/run', input, {
            timeoutMs: CONFIG_TIMEOUTS.hdhiveAccount,
            keepOnLeave: true,
          }),
        )
      },
      // 全部签到在后台跑：马上返回 202 和任务状态，进度用 checkinJob() 查
      async startCheckinAll() {
        const data = unwrap<{ job?: HdhiveCheckinJob | null }>(
          await api.post('/admin/api/hdhive/checkin/run', { scope: 'all' }, { keepOnLeave: true }),
        )
        return data?.job ?? null
      },
      // 最近一轮全部签到；服务启动后还没跑过时是 null
      async checkinJob() {
        const data = unwrap<{ job?: HdhiveCheckinJob | null }>(
          await api.get('/admin/api/hdhive/checkin/job'),
        )
        return data?.job ?? null
      },
    },
    deadletters: {
      async list(input: { includeHandled?: boolean } = {}) {
        return unwrap<DeadletterList>(
          await api.get(
            '/admin/api/deadletters',
            input.includeHandled ? { include_handled: 1 } : undefined,
          ),
        )
      },
      // 没补发成功时后端回 409，消息里写了原因；错误码见 admin/routes_deadletter.py（DeadletterInbox 按码提示）
      async replay(id: string) {
        return unwrap<{ ok?: boolean; action?: 'resent' | 'requeued' }>(
          await api.post(
            `/admin/api/deadletters/${encodeURIComponent(id)}/replay`,
            {},
            { timeoutMs: CONFIG_TIMEOUTS.deadletterReplay, keepOnLeave: true },
          ),
        )
      },
      async dismiss(id: string) {
        await api.post(
          `/admin/api/deadletters/${encodeURIComponent(id)}/dismiss`,
          {},
          { keepOnLeave: true },
        )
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
        return P<SaveResult>(
          '/import',
          {
            file: input.file,
            ...(input.passphrase ? { passphrase: input.passphrase } : {}),
          },
          undefined,
          { keepOnLeave: true },
        )
      },
    },
  }
}

export type ConfigApi = ReturnType<typeof useConfigApi>
