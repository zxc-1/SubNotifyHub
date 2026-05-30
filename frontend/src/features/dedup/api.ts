// features/dedup/api.ts —— Dedup API 薄封装
// 后端：services/dedup/api/* （挂在 /admin/api/dedup 下）
// envelope：所有响应均包 { success, data, error?, timestamp, trace_id }，使用 unwrap 解开。

import { useApi } from '@/composables/useApi'
import { ApiError } from '@/api/errors'

const PREFIX = '/admin/api/dedup'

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

// ============ 领域类型（核心） ============

export type ScanTarget = '115' | 'emby' | 'all'

export interface ScanStartInput {
  target?: ScanTarget
  video_only?: boolean
  recursive?: boolean
  path_filter?: string | null
  scope_cid?: string | number | null
  emby_library?: string | null
}

export interface ScanStatus {
  task_id?: string
  status: string
  target?: ScanTarget
  total?: number
  scanned?: number
  found_groups?: number
  current_path?: string
  started_at?: number
  finished_at?: number
  error?: string
  [key: string]: unknown
}

export interface ActiveScan {
  active: boolean
  task_id?: string
  status?: ScanStatus
}

export interface GroupListItem {
  group_id: string
  file_count: number
  total_size: number
  reclaimable_size: number
  match_type?: 'exact' | 'media_id' | 'similarity' | string
  media_type?: 'movie' | 'series' | 'adult' | string
  // 后端 GroupSummaryItem 实际字段（services/dedup/api/_schemas/groups.py）
  media_title?: string
  media_id?: string | null
  recommended_file_id?: string
  best_score?: number | null
  worst_score?: number | null
  is_exact_duplicate?: boolean
  // 适配层注入（representative_title = media_title），供 GroupGrid/GroupDrawer 直接渲染
  representative_title?: string
  representative_path?: string
  poster_url?: string
  score_diff?: number
  [key: string]: unknown
}

export interface GroupListResponse {
  items: GroupListItem[]
  total: number
  page: number
  page_size: number
}

export interface GroupDetail extends GroupListItem {
  files: GroupFile[]
  [key: string]: unknown
}

export interface GroupFile {
  file_id: string
  path: string
  size: number
  source?: '115' | 'emby' | string
  title?: string
  resolution?: string
  duration?: number
  rating?: number | string
  modified_at?: number
  recommend?: 'keep' | 'remove' | 'review'
  [key: string]: unknown
}

export interface MonitorConfig {
  enabled: boolean
  watch_paths?: string[]
  exclude_paths?: string[]
  emby_libraries?: string[]
  action_default?: 'keep_new' | 'keep_old' | 'merge' | 'ignore' | 'pending'
  strategy?: 'notify' | 'merge' | 'keep_best' | 'pending'
  score_threshold?: number
  notify?: boolean
  [key: string]: unknown
}

export interface MonitorLog {
  log_id: string
  ts?: number
  timestamp?: number | string
  level?: 'info' | 'warn' | 'error'
  source?: '115' | 'emby' | string
  path?: string
  file_path?: string
  title?: string
  file_name?: string
  media_id?: string
  duplicate_of?: string
  new_score?: number
  existing_score?: number
  action_taken?: string
  result?: string
  decision?: 'keep_new' | 'keep_old' | 'merge' | 'ignore' | 'pending'
  notes?: string
  [key: string]: unknown
}

export interface NotifyConfig {
  enabled?: boolean
  telegram_chat_id?: string | number
  webhook_url?: string
  events?: string[]
  [key: string]: unknown
}

export interface ScheduleConfig {
  enabled: boolean
  cron?: string
  target?: ScanTarget
  options?: ScanStartInput
  next_run?: number
  last_run?: number
  [key: string]: unknown
}

export interface PendingItem {
  item_id: string
  ts: number
  group_id?: string
  title?: string
  path?: string
  reason?: string
  [key: string]: unknown
}

export interface PageQuery extends Record<string, unknown> {
  page?: number
  page_size?: number
}

export interface OperationItem {
  op_id: string
  ts: number
  kind: string
  target_count?: number
  status?: 'success' | 'failed' | 'partial'
  undoable?: boolean
  [key: string]: unknown
}

export interface WhitelistItem {
  item_id: string
  kind: 'file' | 'directory'
  value: string
  added_at?: number
  [key: string]: unknown
}

export interface TemplateItem {
  name: string
  display_name?: string
  description?: string
  rules?: Record<string, unknown>
  active?: boolean
  is_builtin?: boolean
  [key: string]: unknown
}

export interface EmbyLibrary {
  id: string
  name: string
  [key: string]: unknown
}

export interface Cloud115Folder {
  cid: string
  name: string
  parent?: string
  [key: string]: unknown
}

// ============ 主 API 工厂 ============

export function useDedupApi() {
  const api = useApi()
  const G = async <T>(path: string, params?: Record<string, unknown>, opts?: { cacheMs?: number }): Promise<T> =>
    unwrap<T>(await api.get<unknown>(`${PREFIX}${path}`, params, opts))
  const P = async <T>(path: string, body?: unknown, params?: Record<string, unknown>): Promise<T> =>
    unwrap<T>(await api.post<unknown>(`${PREFIX}${path}` + qs(params), body))
  const PUT = async <T>(path: string, body?: unknown): Promise<T> =>
    unwrap<T>(await api.put<unknown>(`${PREFIX}${path}`, body))
  const DEL = async <T>(path: string, params?: Record<string, unknown>): Promise<T> =>
    unwrap<T>(await api.del<unknown>(`${PREFIX}${path}` + qs(params)))

  function qs(params?: Record<string, unknown>): string {
    if (!params) return ''
    const sp = new URLSearchParams()
    for (const [k, v] of Object.entries(params)) {
      if (v === undefined || v === null || v === '') continue
      if (Array.isArray(v)) v.forEach((x) => sp.append(k, String(x)))
      else sp.set(k, String(v))
    }
    const s = sp.toString()
    return s ? `?${s}` : ''
  }

  return {
    // ===== scan =====
    scan: {
      start(input: ScanStartInput) {
        return P<ScanStatus>('/scan/start', {
          target: input.target ?? 'all',
          video_only: input.video_only !== false,
          recursive: input.recursive !== false,
          path_filter: input.path_filter ?? null,
          scope_cid: input.scope_cid ?? null,
          emby_library: input.emby_library ?? null,
        })
      },
      active() {
        return G<ActiveScan>('/scan/active')
      },
      status(taskId: string) {
        return G<ScanStatus>(`/scan/${encodeURIComponent(taskId)}`)
      },
      cancel(taskId: string) {
        return P<{ ok?: boolean }>(`/scan/${encodeURIComponent(taskId)}/cancel`)
      },
      pause(taskId: string) {
        return P<{ ok?: boolean }>(`/scan/${encodeURIComponent(taskId)}/pause`)
      },
      resume(taskId: string) {
        return P<{ ok?: boolean }>(`/scan/${encodeURIComponent(taskId)}/resume`)
      },
      sseUrl(taskId: string): string {
        return `${PREFIX}/scan/${encodeURIComponent(taskId)}/sse`
      },
    },

    // ===== groups =====
    groups: {
      // 后端返回 { groups, total_count, ... }；归一为 store 期望的 { items, total }。
      async list(params: {
        page?: number
        page_size?: number
        sort?: string
        media_type?: string
        match_type?: string
        path_filter?: string
      }): Promise<GroupListResponse> {
        const r = await G<{
          groups?: GroupListItem[]
          total_count?: number
          page?: number
          page_size?: number
        }>('/groups', params)
        return {
          items: (r.groups ?? []).map((g) => ({
            ...g,
            representative_title: g.media_title ?? g.representative_title,
          })),
          total: r.total_count ?? 0,
          page: r.page ?? params.page ?? 1,
          page_size: r.page_size ?? params.page_size ?? 50,
        }
      },
      // detail：media_title → representative_title；files[].name → title。
      async detail(groupId: string): Promise<GroupDetail> {
        const r = await G<GroupDetail & { media_title?: string; files?: GroupFile[] }>(
          `/groups/${encodeURIComponent(groupId)}`,
        )
        return {
          ...r,
          representative_title: r.media_title ?? r.representative_title,
          files: (r.files ?? []).map((f) => ({
            ...f,
            title: f.title ?? (f as { name?: string }).name,
          })),
        }
      },
    },

    // ===== files =====
    files: {
      detail(fileId: string) {
        return G<GroupFile>(`/files/${encodeURIComponent(fileId)}`)
      },
      recommend(fileId: string) {
        return G<{ recommend: string; reason?: string }>(
          `/files/${encodeURIComponent(fileId)}/recommend`,
        )
      },
      whitelist(fileId: string) {
        return P<WhitelistItem>(`/files/${encodeURIComponent(fileId)}/whitelist`)
      },
      clean(fileId: string) {
        return P<{ ok?: boolean }>(`/files/${encodeURIComponent(fileId)}/clean`)
      },
      thumbnailUrl(fileId: string) {
        return `${PREFIX}/files/${encodeURIComponent(fileId)}/thumbnail`
      },
    },

    // ===== clean =====
    clean: {
      preview(body: { file_ids: string[] }) {
        return P<{ items: GroupFile[]; total_size: number }>('/clean/preview', body)
      },
      execute(body: { file_ids: string[] }) {
        return P<{ ok?: boolean; op_id?: string }>('/clean/execute', body)
      },
      batch(body: { group_ids: string[]; recommend_only?: boolean }) {
        return P<{ ok?: boolean; op_id?: string }>('/clean/batch', body)
      },
    },

    // ===== monitor =====
    monitor: {
      config() {
        return G<MonitorConfig>('/monitor/config')
      },
      saveConfig(cfg: MonitorConfig) {
        return PUT<MonitorConfig>('/monitor/config', cfg)
      },
      // 后端返回 { logs, total_count }；归一为 { items, total }。
      async logs(params: PageQuery & { range?: string; level?: string }) {
        const r = await G<{ logs?: MonitorLog[]; total_count?: number }>('/monitor/logs', params)
        return { items: r.logs ?? [], total: r.total_count ?? 0 }
      },
      // 后端返回 { items, total_count }；归一 total 字段名。
      async logsPending() {
        const r = await G<{ items?: MonitorLog[]; total_count?: number }>('/monitor/logs/pending')
        return { items: r.items ?? [], total: r.total_count ?? 0 }
      },
      logDetail(logId: string) {
        return G<MonitorLog>(`/monitor/logs/${encodeURIComponent(logId)}`)
      },
      keepNew(logId: string) {
        return P<{ ok?: boolean }>(`/monitor/logs/${encodeURIComponent(logId)}/keep_new`)
      },
      keepOld(logId: string) {
        return P<{ ok?: boolean }>(`/monitor/logs/${encodeURIComponent(logId)}/keep_old`)
      },
      merge(logId: string) {
        return P<{ ok?: boolean }>(`/monitor/logs/${encodeURIComponent(logId)}/merge`)
      },
      ignore(logId: string) {
        return P<{ ok?: boolean }>(`/monitor/logs/${encodeURIComponent(logId)}/ignore`)
      },
      logsBatch(body: { log_ids: string[]; action: 'keep_new' | 'keep_old' | 'merge' | 'ignore' }) {
        return P<{ ok?: boolean }>('/monitor/logs/batch', body)
      },
    },

    // ===== notify =====
    notify: {
      config() {
        return G<NotifyConfig>('/notify/config')
      },
      saveConfig(cfg: NotifyConfig) {
        return PUT<NotifyConfig>('/notify/config', cfg)
      },
    },

    // ===== operations =====
    operations: {
      // 后端返回 { logs, total_count }；归一为 { items, total }。
      async list(params: PageQuery) {
        const r = await G<{ logs?: OperationItem[]; total_count?: number }>('/operations', params)
        return { items: r.logs ?? [], total: r.total_count ?? 0 }
      },
      detail(opId: string) {
        return G<OperationItem>(`/operations/${encodeURIComponent(opId)}`)
      },
      undo(opId: string) {
        return P<{ ok?: boolean }>(`/operations/${encodeURIComponent(opId)}/undo`)
      },
    },

    // ===== pending =====
    pending: {
      // 后端返回 { items, total_count }；归一 total 字段名。
      async list(params: PageQuery) {
        const r = await G<{ items?: PendingItem[]; total_count?: number }>('/pending', params)
        return { items: r.items ?? [], total: r.total_count ?? 0 }
      },
      approve(itemId: string) {
        return P<{ ok?: boolean }>(`/pending/${encodeURIComponent(itemId)}/approve`)
      },
      reject(itemId: string) {
        return P<{ ok?: boolean }>(`/pending/${encodeURIComponent(itemId)}/reject`)
      },
      batchApprove(body: { item_ids: string[] }) {
        return P<{ ok?: boolean }>('/pending/batch/approve', body)
      },
      batchReject(body: { item_ids: string[] }) {
        return P<{ ok?: boolean }>('/pending/batch/reject', body)
      },
    },

    // ===== schedule =====
    schedule: {
      config() {
        return G<ScheduleConfig>('/schedule/config')
      },
      saveConfig(cfg: ScheduleConfig) {
        return PUT<ScheduleConfig>('/schedule/config', cfg)
      },
      status() {
        return G<{ enabled: boolean; next_run?: number; last_run?: number }>('/schedule/status')
      },
      trigger() {
        return P<{ ok?: boolean; task_id?: string }>('/schedule/trigger')
      },
    },

    // ===== sources =====
    sources: {
      cloud115Folders(parent?: string) {
        return G<{ items: Cloud115Folder[] }>('/sources/115/folders', parent ? { parent } : undefined, { cacheMs: 120000 })
      },
      cloud115DownPaths() {
        return G<{ items: string[] }>('/sources/115/downpaths')
      },
      embyLibraries() {
        return G<{ items: EmbyLibrary[] }>('/sources/emby/libraries', undefined, { cacheMs: 120000 })
      },
    },

    // ===== templates =====
    templates: {
      // 后端返回 { templates, active_template, total_count }；归一为 { items, active }。
      async list() {
        const r = await G<{
          templates?: TemplateItem[]
          active_template?: string | null
          total_count?: number
        }>('/templates')
        return { items: r.templates ?? [], active: r.active_template ?? undefined }
      },
      active() {
        return G<TemplateItem | null>('/templates/active')
      },
      setActive(name: string) {
        return P<{ ok?: boolean; message?: string; display_name?: string }>(
          `/templates/${encodeURIComponent(name)}/activate`,
        )
      },
      save(name: string, body: TemplateItem) {
        return PUT<TemplateItem>(`/templates/${encodeURIComponent(name)}`, body)
      },
      remove(name: string) {
        return DEL<{ ok?: boolean }>(`/templates/${encodeURIComponent(name)}`)
      },
    },

    // ===== whitelist =====
    whitelist: {
      // 后端返回 { items, total_count, ... }；归一 total 字段名。
      async list(params: PageQuery) {
        const r = await G<{ items?: WhitelistItem[]; total_count?: number }>('/whitelist', params)
        return { items: r.items ?? [], total: r.total_count ?? 0 }
      },
      addFile(value: string) {
        return P<WhitelistItem>('/whitelist/file', { value })
      },
      addDirectory(value: string) {
        return P<WhitelistItem>('/whitelist/directory', { value })
      },
      addBatch(body: { kind: 'file' | 'directory'; values: string[] }) {
        return P<{ ok?: boolean }>('/files/whitelist/batch', body)
      },
      remove(itemId: string) {
        return DEL<{ ok?: boolean }>(`/whitelist/${encodeURIComponent(itemId)}`)
      },
    },

    // ===== config / status / export =====
    config: {
      get() {
        return G<Record<string, unknown>>('/config')
      },
      status() {
        return G<{ ok: boolean; details?: Record<string, unknown> }>('/config/status')
      },
    },
    selectPreview(body: { group_ids?: string[]; file_ids?: string[] }) {
      return P<{ items: GroupFile[]; total_size: number }>('/select/preview', body)
    },
    exportSummary() {
      return G<Record<string, unknown>>('/export')
    },
    exportCsv() {
      return G<string>('/export/csv')
    },
  }
}

export type DedupApi = ReturnType<typeof useDedupApi>
