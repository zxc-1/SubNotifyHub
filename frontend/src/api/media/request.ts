// api/media/request.ts —— 原生媒体后端的写请求
//
// 一次用户意图（点一次按钮、提交一次表单）对应一个幂等键。发出去没拿到结果（网络断、超时、
// 代理自己回的 5xx）时记为「结果未知」：界面给「再试一次」，重发用同一个键，后端会返回第一次的结果；
// 请求内容一变就换新键，否则后端回 409 IDEMPOTENCY_CONFLICT。结果未知的意图记进 sessionStorage，
// 刷新页面后还能提示用户核对；带密码、验证码、分享链接的请求只记描述，不落盘请求体。
import { computed, reactive } from 'vue'
import type { ApiClient, RequestOptions } from '@/api/client'
import { AbortError, ApiError, NetworkError, TimeoutError } from '@/api/errors'
import { newIdempotencyKey } from './idempotency'

export type WriteMethod = 'POST' | 'PUT' | 'PATCH' | 'DELETE'
export type IntentState = 'idle' | 'sending' | 'accepted' | 'failed' | 'unknown'

export interface IntentInit {
  method: WriteMethod
  path: string
  body?: unknown
  /** 给人看的一句话，例如「取消任务：绝命毒师」；结果未确认时显示在页头 */
  description: string
  /** 请求体里有密码、验证码或分享链接 */
  sensitive?: boolean
}

export interface WriteIntent<T = unknown> {
  readonly key: string
  readonly method: WriteMethod
  readonly path: string
  readonly body: unknown
  readonly description: string
  readonly sensitive: boolean
  readonly createdAt: number
  state: IntentState
  result?: T
  error?: unknown
}

export interface PendingWrite {
  key: string
  method: WriteMethod
  path: string
  /** 敏感请求为 null：刷新后只能提示去核对，不能原样重发 */
  body: unknown
  description: string
  sensitive: boolean
  createdAt: number
}

export const WRITE_TIMEOUT_MS = 30_000
export const PENDING_STORAGE_KEY = 'snh.media.pendingWrites.v1'
const PENDING_TTL_MS = 24 * 3600_000
const METHODS: ReadonlySet<string> = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])

export class WriteOutcomeUnknownError extends Error {
  constructor(
    public readonly intent: WriteIntent,
    public readonly reason: unknown,
  ) {
    super('请求已经发出，但没收到结果，不确定是否已经生效')
    this.name = 'WriteOutcomeUnknownError'
  }
}

/** 结果未确认的写请求（含本页新出的）；刷新后由 restorePending 从 sessionStorage 读回 */
export const pendingWrites = reactive<PendingWrite[]>([])

/**
 * 上次页面留下、这次启动时恢复的那些。页头只提示这些：本页新出的结果未知由各自的位置
 * （详情抽屉、调度条）就地提示和重发，两处都提示会让用户分不清该点哪个。
 */
const restoredKeys = reactive(new Set<string>())
export const restoredPending = computed(() => pendingWrites.filter((p) => restoredKeys.has(p.key)))

export function createIntent<T = unknown>(init: IntentInit): WriteIntent<T> {
  return reactive({
    key: newIdempotencyKey(),
    method: init.method,
    path: init.path,
    body: init.body,
    description: init.description,
    sensitive: init.sensitive ?? false,
    createdAt: Date.now(),
    state: 'idle',
  }) as WriteIntent<T>
}

/** 请求体不变就沿用原意图（同一个键）；变了就是一次新意图，换新键。 */
export function reviseIntent<T>(intent: WriteIntent<T>, body: unknown): WriteIntent<T> {
  if (JSON.stringify(body) === JSON.stringify(intent.body)) return intent
  return createIntent<T>({ ...intent, body })
}

export async function sendIntent<T>(api: ApiClient, intent: WriteIntent<T>): Promise<T> {
  intent.state = 'sending'
  const opts: RequestOptions = {
    headers: { 'Idempotency-Key': intent.key },
    keepOnLeave: true,
    timeoutMs: WRITE_TIMEOUT_MS,
  }
  try {
    const result = await dispatch<T>(api, intent, opts)
    intent.state = 'accepted'
    intent.result = result
    intent.error = undefined
    forgetPending(intent.key)
    return result
  } catch (err) {
    intent.error = err
    if (isOutcomeUnknown(err)) {
      intent.state = 'unknown'
      rememberPending(intent)
      throw new WriteOutcomeUnknownError(intent, err)
    }
    intent.state = 'failed'
    forgetPending(intent.key)
    throw err
  }
}

function dispatch<T>(api: ApiClient, intent: WriteIntent<T>, opts: RequestOptions): Promise<T> {
  switch (intent.method) {
    case 'POST':
      return api.post<T>(intent.path, intent.body, opts)
    case 'PUT':
      return api.put<T>(intent.path, intent.body, opts)
    case 'PATCH':
      return api.patch<T>(intent.path, intent.body, opts)
    case 'DELETE':
      if (intent.body !== undefined && intent.body !== null) {
        return Promise.reject(new Error('DELETE 不能带请求体，版本号放查询参数'))
      }
      return api.del<T>(intent.path, opts)
  }
}

/** 没拿到后端自己的答复：网络错误、超时、取消，或代理回的不带错误码的 5xx。 */
function isOutcomeUnknown(err: unknown): boolean {
  if (err instanceof NetworkError || err instanceof TimeoutError || err instanceof AbortError) {
    return true
  }
  return err instanceof ApiError && err.status >= 500 && !err.code
}

function rememberPending(intent: WriteIntent): void {
  const entry: PendingWrite = {
    key: intent.key,
    method: intent.method,
    path: intent.path,
    body: intent.sensitive ? null : (intent.body ?? null),
    description: intent.description,
    sensitive: intent.sensitive,
    createdAt: intent.createdAt,
  }
  const index = pendingWrites.findIndex((p) => p.key === intent.key)
  if (index >= 0) pendingWrites.splice(index, 1, entry)
  else pendingWrites.push(entry)
  persistPending()
}

export function forgetPending(key: string): void {
  const index = pendingWrites.findIndex((p) => p.key === key)
  if (index >= 0) pendingWrites.splice(index, 1)
  restoredKeys.delete(key)
  persistPending()
}

/** 页面加载时调用一次：恢复上次没确认结果的写请求，丢弃 24 小时之前的。 */
export function restorePending(now: number = Date.now()): void {
  let raw: unknown = []
  try {
    raw = JSON.parse(sessionStorage.getItem(PENDING_STORAGE_KEY) ?? '[]')
  } catch (err) {
    console.warn('[media] 待核对的写请求记录读不出来，已忽略：', err)
  }
  const entries = (Array.isArray(raw) ? raw : []).filter(
    (p): p is PendingWrite => isPendingWrite(p) && now - p.createdAt < PENDING_TTL_MS,
  )
  pendingWrites.splice(0, pendingWrites.length, ...entries)
  restoredKeys.clear()
  for (const entry of entries) restoredKeys.add(entry.key)
  persistPending()
}

/** 从待核对列表原样重发（同一个键）。敏感请求没有请求体，不能重发。 */
export function resendPending<T = unknown>(api: ApiClient, entry: PendingWrite): Promise<T> {
  if (entry.sensitive) return Promise.reject(new Error('这条请求含敏感信息，刷新后不能原样重发'))
  const intent = reactive({ ...entry, state: 'idle' }) as WriteIntent<T>
  return sendIntent<T>(api, intent)
}

function isPendingWrite(value: unknown): value is PendingWrite {
  if (typeof value !== 'object' || value === null) return false
  const v = value as Record<string, unknown>
  return (
    typeof v.key === 'string' &&
    typeof v.path === 'string' &&
    typeof v.method === 'string' &&
    METHODS.has(v.method) &&
    typeof v.description === 'string' &&
    typeof v.sensitive === 'boolean' &&
    typeof v.createdAt === 'number'
  )
}

function persistPending(): void {
  try {
    sessionStorage.setItem(PENDING_STORAGE_KEY, JSON.stringify(pendingWrites))
  } catch (err) {
    console.warn('[media] 待核对的写请求存不进 sessionStorage，只保留在当前页面：', err)
  }
}
