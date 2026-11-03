// features/rapid/api.ts —— 网盘秒传 API 薄封装
// 后端：admin/routes_netdisk_rapid.py，挂在 /api/netdisk-rapid（注意：不带 /admin 前缀，与 dedup 不同）
// envelope：所有响应均包 { success, data, error?, timestamp, trace_id }，使用 unwrap 解开。

import { useApi } from '@/composables/useApi'
import { ApiError } from '@/api/errors'
import type {
  RapidAttemptView,
  RapidBatchView,
  RapidCreateReceipt,
  RapidLoginSessionView,
  RapidMediaResolvePage,
  RapidSourceCapabilities,
  RapidProviderCapability,
  RapidSourceConfigResult,
  RapidShareListInput,
  RapidShareListing,
  RapidShareSelectionInput,
  RapidShareSelectionReceipt,
  RapidSubmitReceipt,
  RapidTaskDeleteResult,
  RapidTaskPage,
  RapidTaskView,
} from './types'

const PREFIX = '/api/netdisk-rapid'

// ============ envelope ============

interface SuccessEnvelope<T> {
  success: true
  data: T
  timestamp?: string
  trace_id?: string
}
interface ErrorEnvelope {
  success: false
  error: { code: string; message: string; details?: unknown }
  timestamp?: string
  trace_id?: string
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
  if (!isEnvelope(raw)) return raw as T
  if (raw.success) return (raw as SuccessEnvelope<T>).data
  const err = (raw as ErrorEnvelope).error
  throw new ApiError(err?.message ?? '操作失败', 400, err?.code, err?.details)
}

// ============ API ============

export interface ListTasksParams {
  limit?: number
  cursor?: string | null
  /** 单值或逗号分隔多值，任一匹配即命中 */
  status?: string | null
  /** desc = 最新在前；后端默认 asc */
  order?: 'asc' | 'desc'
  /** 按名字搜索：source_path 子串，只忽略 ASCII 大小写；搜索时 status_counts 只数命中的 */
  q?: string
}

export interface RapidApi {
  capabilities: {
    get(refresh?: boolean, signal?: AbortSignal): Promise<RapidSourceCapabilities>
  }
  sources: {
    list(signal?: AbortSignal): Promise<RapidProviderCapability[]>
    configure(providerId: string, values: Record<string, string>): Promise<RapidSourceConfigResult>
  }
  login: {
    start(providerId: string, method: 'qr'): Promise<RapidLoginSessionView>
    poll(sessionId: string, signal?: AbortSignal): Promise<RapidLoginSessionView>
    cancel(sessionId: string): Promise<{ session_id: string; cancelled: boolean }>
  }
  shares: {
    list(input: RapidShareListInput, signal?: AbortSignal): Promise<RapidShareListing>
    selection(input: RapidShareSelectionInput): Promise<RapidShareSelectionReceipt>
  }
  tasks: {
    list(params?: ListTasksParams, signal?: AbortSignal): Promise<RapidTaskPage>
    get(taskId: string, signal?: AbortSignal): Promise<RapidTaskView>
    create(payload: Record<string, unknown>): Promise<RapidCreateReceipt>
    attempts(taskId: string, signal?: AbortSignal): Promise<RapidAttemptView[]>
    retry(taskId: string): Promise<RapidSubmitReceipt>
    confirm(taskId: string): Promise<RapidSubmitReceipt>
    cancel(taskId: string): Promise<RapidTaskView>
    delete(taskId: string): Promise<RapidTaskDeleteResult>
  }
  batches: {
    get(batchId: string, signal?: AbortSignal): Promise<RapidBatchView>
    retry(batchId: string): Promise<RapidBatchView>
    cancel(batchId: string): Promise<RapidBatchView>
  }
  media: {
    // 批量解析文件名的媒体信息（海报/标题/年份），key 由调用方定（这里用 task_id）。
    resolve(
      items: Array<{ key: string; name: string }>,
      signal?: AbortSignal,
    ): Promise<RapidMediaResolvePage>
  }
  targets: {
    // 保存位置选择器：列出某个 115 目录下的子文件夹。
    cloud115Folders(
      cid: string,
      options?: { offset?: number; signal?: AbortSignal },
    ): Promise<Rapid115FolderPage>
  }
}

export interface Rapid115Folder {
  cid: string
  name: string
}

export interface Rapid115FolderPage {
  folders: Rapid115Folder[]
  total: number | null
  /** 还有下一页时给出下一页的 offset，否则为 null */
  next_offset: number | null
}

// 目录浏览接口挂在去重的 sources 下（admin/api/dedup），和 Rapid 的 115 目标读同一个 CLOUD115_COOKIE。
const CLOUD115_FOLDERS_URL = '/admin/api/dedup/sources/115/folders'
const CLOUD115_FOLDER_PAGE = 200

interface Cloud115FoldersRaw {
  offset?: number
  limit?: number
  total?: number | null
  folders?: Array<{ cid: number | string; name: string }>
}

function folderPage(raw: Cloud115FoldersRaw): Rapid115FolderPage {
  const folders = (raw.folders ?? []).map((f) => ({ cid: String(f.cid), name: String(f.name) }))
  const offset = Number(raw.offset ?? 0)
  const limit = Number(raw.limit ?? CLOUD115_FOLDER_PAGE)
  const total = typeof raw.total === 'number' ? raw.total : null
  const more = total != null ? offset + limit < total : folders.length >= limit
  return { folders, total, next_offset: more ? offset + limit : null }
}

export function useRapidApi(): RapidApi {
  const api = useApi()
  return {
    capabilities: {
      async get(refresh = false, signal) {
        const raw = await api.get(
          `${PREFIX}/capabilities`,
          refresh ? { refresh: true } : undefined,
          { signal },
        )
        return unwrap<RapidSourceCapabilities>(raw)
      },
    },
    sources: {
      async list(signal) {
        const raw = await api.get(`${PREFIX}/sources`, undefined, { signal })
        return unwrap<{ items: RapidProviderCapability[] }>(raw).items
      },
      async configure(providerId, values) {
        const raw = await api.put(`${PREFIX}/sources/${encodeURIComponent(providerId)}`, { values })
        return unwrap<RapidSourceConfigResult>(raw)
      },
    },
    login: {
      async start(providerId, method) {
        const raw = await api.post(`${PREFIX}/login-sessions`, { provider_id: providerId, method })
        return unwrap<RapidLoginSessionView>(raw)
      },
      async poll(sessionId, signal) {
        // 百度扫码事件走约 30 秒的长轮询，一次轮询可能挂起到上游返回，超时要比默认 15s 宽。
        const raw = await api.get(
          `${PREFIX}/login-sessions/${encodeURIComponent(sessionId)}`,
          undefined,
          { signal, timeoutMs: 45000 },
        )
        return unwrap<RapidLoginSessionView>(raw)
      },
      async cancel(sessionId) {
        const raw = await api.del(`${PREFIX}/login-sessions/${encodeURIComponent(sessionId)}`)
        return unwrap<{ session_id: string; cancelled: boolean }>(raw)
      },
    },
    shares: {
      async list(input, signal) {
        const raw = await api.post(`${PREFIX}/shares/list`, input, { signal })
        return unwrap<RapidShareListing>(raw)
      },
      async selection(input) {
        const raw = await api.post(`${PREFIX}/shares/selection`, input)
        return unwrap<RapidShareSelectionReceipt>(raw)
      },
    },
    tasks: {
      async list(params = {}, signal) {
        const query: Record<string, unknown> = {}
        if (params.limit != null) query.limit = params.limit
        if (params.cursor) query.cursor = params.cursor
        if (params.status) query.status = params.status
        if (params.order) query.order = params.order
        if (params.q) query.q = params.q
        const raw = await api.get(`${PREFIX}/tasks`, query, { signal })
        return unwrap<RapidTaskPage>(raw)
      },
      async get(taskId, signal) {
        const raw = await api.get(`${PREFIX}/tasks/${encodeURIComponent(taskId)}`, undefined, {
          signal,
        })
        return unwrap<RapidTaskView>(raw)
      },
      async create(payload) {
        const raw = await api.post(`${PREFIX}/tasks`, payload)
        return unwrap<RapidCreateReceipt>(raw)
      },
      async attempts(taskId, signal) {
        const raw = await api.get(
          `${PREFIX}/tasks/${encodeURIComponent(taskId)}/attempts`,
          undefined,
          { signal },
        )
        return unwrap<{ items: RapidAttemptView[] }>(raw).items
      },
      async retry(taskId) {
        const raw = await api.post(`${PREFIX}/tasks/${encodeURIComponent(taskId)}/retry`)
        return unwrap<RapidSubmitReceipt>(raw)
      },
      async confirm(taskId) {
        const raw = await api.post(`${PREFIX}/tasks/${encodeURIComponent(taskId)}/confirm`)
        return unwrap<RapidSubmitReceipt>(raw)
      },
      async cancel(taskId) {
        const raw = await api.post(`${PREFIX}/tasks/${encodeURIComponent(taskId)}/cancel`)
        return unwrap<RapidTaskView>(raw)
      },
      async delete(taskId) {
        const raw = await api.del(`${PREFIX}/tasks/${encodeURIComponent(taskId)}`)
        return unwrap<RapidTaskDeleteResult>(raw)
      },
    },
    batches: {
      async get(batchId, signal) {
        const raw = await api.get(`${PREFIX}/batches/${encodeURIComponent(batchId)}`, undefined, {
          signal,
        })
        return unwrap<RapidBatchView>(raw)
      },
      async retry(batchId) {
        const raw = await api.post(`${PREFIX}/batches/${encodeURIComponent(batchId)}/retry`)
        return unwrap<RapidBatchView>(raw)
      },
      async cancel(batchId) {
        const raw = await api.post(`${PREFIX}/batches/${encodeURIComponent(batchId)}/cancel`)
        return unwrap<RapidBatchView>(raw)
      },
    },
    media: {
      async resolve(items, signal) {
        // 首次解析要打 TMDB + 下载海报，给比默认 15s 更宽的超时。
        const raw = await api.post(
          `${PREFIX}/media/resolve`,
          { items },
          { signal, timeoutMs: 30000 },
        )
        return unwrap<RapidMediaResolvePage>(raw)
      },
    },
    targets: {
      async cloud115Folders(cid, options = {}) {
        const query = { cid, offset: options.offset ?? 0, limit: CLOUD115_FOLDER_PAGE }
        const raw = await api.get(CLOUD115_FOLDERS_URL, query, { signal: options.signal })
        return folderPage(unwrap<Cloud115FoldersRaw>(raw))
      },
    },
  }
}
