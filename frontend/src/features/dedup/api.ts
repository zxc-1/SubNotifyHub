// features/dedup/api.ts —— Dedup API 薄封装
// 后端：services/dedup/api/* （挂在 /admin/api/dedup 下）
// envelope：所有响应均包 { success, data, error?, timestamp, trace_id }，使用 unwrap 解开。

import { useApi } from '@/composables/useApi'
import { ApiError } from '@/api/errors'
import { extractMediaHelpFileName } from './utils'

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

function stripVideoExtension(value: string): string {
  return value.replace(/\.(mkv|mp4|avi|wmv|mov|flv|m4v|ts|m2ts|webm|rmvb|rm|iso)$/i, '')
}

function displayTitle(value: unknown): string | undefined {
  const decoded = extractMediaHelpFileName(value)
  const raw = decoded ?? String(value ?? '').trim()
  return raw ? stripVideoExtension(raw) : undefined
}

// 列表卡片与详情抽屉共用：files[].name → title（STRM 的 name 是 MediaHelp URL，取其 fileName）
function normalizeFiles(files: GroupFile[] | undefined): GroupFile[] {
  return (files ?? []).map((f) => ({ ...f, title: displayTitle(f.title ?? f.name ?? f.path) }))
}

function normalizeScanStatus(raw: ScanStatus | Record<string, unknown> | null | undefined): ScanStatus {
  const r = (raw ?? {}) as Record<string, unknown>
  const {
    active: _active,
    has_active: _hasActive,
    total_count: _totalCount,
    scanned_count: _scannedCount,
    duplicate_groups: _duplicateGroups,
    ...rest
  } = r
  const normalized: ScanStatus = {
    ...rest,
    status: String(r.status ?? 'unknown'),
  }
  if (r.task_id != null) normalized.task_id = String(r.task_id)
  if (r.total != null || r.total_count != null) normalized.total = Number(r.total ?? r.total_count)
  if (r.scanned != null || r.scanned_count != null)
    normalized.scanned = Number(r.scanned ?? r.scanned_count)
  if (r.found_groups != null || r.duplicate_groups != null)
    normalized.found_groups = Number(r.found_groups ?? r.duplicate_groups)
  if (r.current_path != null) normalized.current_path = String(r.current_path)
  if (r.started_at != null) normalized.started_at = Number(r.started_at)
  if (r.finished_at != null) normalized.finished_at = Number(r.finished_at)
  if (r.error != null) normalized.error = String(r.error)
  return normalized
}

function normalizeActiveScan(raw: ActiveScan | Record<string, unknown> | null | undefined): ActiveScan {
  const r = (raw ?? {}) as Record<string, unknown>
  const active = Boolean(r.active ?? r.has_active)
  if (!active) return { active: false }
  const status =
    typeof r.status === 'object' && r.status !== null
      ? normalizeScanStatus(r.status as ScanStatus)
      : normalizeScanStatus(r)
  return {
    active: true,
    task_id: status.task_id ?? (r.task_id != null ? String(r.task_id) : undefined),
    status,
  }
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
  /** POST /groups/media 的键：通常等于 media_id；集号不是 SxxExx 的剧集为 tmdb:<id>|tv */
  media_lookup_id?: string | null
  recommended_file_id?: string
  best_score?: number | null
  worst_score?: number | null
  is_exact_duplicate?: boolean
  // 适配层注入（representative_title = media_title），供 GroupGrid/GroupDrawer 直接渲染
  representative_title?: string
  representative_path?: string
  poster_url?: string
  score_diff?: number
  /** 本组各版本（与详情同形、同序）；卡片直接列出，不必打开抽屉 */
  files?: GroupFile[]
  [key: string]: unknown
}

/** 当前快照的全量统计（与本次请求的筛选 / 分页无关），顶部统计行用 */
export interface DedupSnapshotSummary {
  groups: number
  files: number
  reclaimable_size: number
  by_media_type: Record<string, number>
}

export interface GroupListResponse {
  items: GroupListItem[]
  total: number
  page: number
  page_size: number
  task_id?: string | null
  snapshot_summary?: DedupSnapshotSummary | null
}

/** POST /groups/media：按 media_id 反查 TMDB 的片名 / 年份 / 海报（纯展示，未命中时 matched=false） */
export interface DedupMediaInfo {
  matched: boolean
  kind: 'movie' | 'tv' | null
  title: string | null
  year: number | null
  rating: number | null
  poster_url: string | null
  backdrop_url: string | null
}

/** GET /scan/history 列表项（只取统计行「上次扫描 · 范围」用到的字段） */
export interface ScanHistoryEntry {
  task_id: string
  scan_time: string
  status: string
  options?: { target?: ScanTarget | string }
}

export interface GroupDetail extends GroupListItem {
  files: GroupFile[]
  [key: string]: unknown
}

export interface GroupFile {
  file_id: string
  path: string
  size: number
  /** 片源（REMUX / BluRay / WEB-DL…），不是存储位置；存储位置看 data_source */
  source?: string | null
  /** 存储来源：115 或 emby（emby 里再按 .strm 区分 STRM / 本地） */
  data_source?: '115' | 'emby' | string
  /** 原始文件名；STRM 时是 MediaHelp 播放 URL，画质信息在其 fileName 参数里 */
  name?: string
  title?: string
  is_recommended?: boolean
  quality_score?: number | null
  score_breakdown?: { total?: number; details?: Record<string, number> } | null
  codec?: string | null
  resolution?: string
  duration?: number
  rating?: number | string
  modified_at?: number
  recommend?: 'keep' | 'remove' | 'review'
  [key: string]: unknown
}

export interface FileRecommendResult {
  file_id: string
  group_id: string
  old_recommended_id?: string | null
  new_reclaimable_size?: number
  message?: string
  [key: string]: unknown
}

export type CleanAction = 'move' | 'trash'
export type CleanLocalAction = 'none' | 'quarantine'

export interface CleanPlanRequest {
  file_ids: string[]
  action: CleanAction
  target_dir?: string | number | null
  local_action?: CleanLocalAction
  task_id?: string | null
}

export interface CleanPlan {
  plan_id: string
  task_id?: string | null
  request?: CleanPlanRequest
  items?: Array<Record<string, unknown>>
  summary?: Record<string, number>
  status?: string
  created_at?: string
  expires_at?: string
  [key: string]: unknown
}

export interface CleanExecutionResult {
  plan_id: string
  status: string
  success_count?: number
  failed_count?: number
  items?: Array<Record<string, unknown>>
  [key: string]: unknown
}

export function cleanPlanBlockedCount(plan: CleanPlan, expectedCount: number): number {
  const summary = plan.summary ?? {}
  const blockedFromItems = (plan.items ?? []).filter(
    (item) => item.allowed === false || item.status === 'blocked',
  ).length
  return Math.max(
    Number(summary.blocked_items ?? 0),
    blockedFromItems,
    expectedCount - Number(summary.executable_items ?? expectedCount),
  )
}

export type MonitorStrategy = 'notify' | 'merge' | 'keep_best' | 'pending'
/** 监控记录的处理结果（services/dedup/api/monitor.py _VALID_MONITOR_LOG_RESULTS） */
export type MonitorLogResult = 'detected' | 'pending' | 'merged' | 'kept_new' | 'kept_existing' | 'ignored'
export type MonitorLogRange = '24h' | '7d' | '30d'

export interface MonitorConfig {
  enabled: boolean
  watch_paths?: string[]
  exclude_paths?: string[]
  emby_libraries?: string[]
  action_default?: 'keep_new' | 'keep_old' | 'merge' | 'ignore' | 'pending'
  strategy?: MonitorStrategy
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
  /** 反查片名 / 海报用的键（store.media 的键），剧集带 |SxxExx 或 |tv */
  media_lookup_id?: string | null
  /** 谁处理的：策略自动处理 / 页面手动处理；待确认与仅通知为 null */
  decided_by?: 'auto' | 'manual' | null
  [key: string]: unknown
}

export interface PageQuery extends Record<string, unknown> {
  page?: number
  page_size?: number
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
  const G = async <T>(
    path: string,
    params?: Record<string, unknown>,
    opts?: { cacheMs?: number },
  ): Promise<T> => unwrap<T>(await api.get<unknown>(`${PREFIX}${path}`, params, opts))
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
      async start(input: ScanStartInput) {
        const r = await P<ScanStatus | Record<string, unknown>>('/scan/start', {
          target: input.target ?? 'all',
          video_only: input.video_only !== false,
          recursive: input.recursive !== false,
          path_filter: input.path_filter ?? null,
          scope_cid: input.scope_cid ?? null,
          emby_library: input.emby_library ?? null,
        })
        return normalizeScanStatus(r)
      },
      async active() {
        return normalizeActiveScan(await G<ActiveScan | Record<string, unknown>>('/scan/active'))
      },
      async status(taskId: string) {
        return normalizeScanStatus(
          await G<ScanStatus | Record<string, unknown>>(`/scan/${encodeURIComponent(taskId)}`),
        )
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
        task_id?: string
      }): Promise<GroupListResponse> {
        // 后端只读 sort_by / sort_order；store 里的 sort 是 'field:dir'，在这里拆开。
        const { sort, ...rest } = params
        const [sortBy, sortOrder] = (sort ?? '').split(':')
        const query = sortBy ? { ...rest, sort_by: sortBy, sort_order: sortOrder || 'desc' } : rest
        const r = await G<{
          groups?: GroupListItem[]
          total_count?: number
          page?: number
          page_size?: number
          task_id?: string | null
          snapshot_summary?: DedupSnapshotSummary | null
        }>('/groups', query)
        return {
          items: (r.groups ?? []).map((g) => ({
            ...g,
            representative_title: displayTitle(g.media_title ?? g.representative_title),
            files: normalizeFiles(g.files),
          })),
          total: r.total_count ?? 0,
          page: r.page ?? params.page ?? 1,
          page_size: r.page_size ?? params.page_size ?? 50,
          task_id: r.task_id ?? params.task_id ?? null,
          snapshot_summary: r.snapshot_summary ?? null,
        }
      },
      // detail：media_title → representative_title；files[].name → title。
      async detail(groupId: string, taskId?: string | null): Promise<GroupDetail> {
        const r = await G<GroupDetail & { media_title?: string; files?: GroupFile[] }>(
          `/groups/${encodeURIComponent(groupId)}`,
          taskId ? { task_id: taskId } : undefined,
        )
        return {
          ...r,
          representative_title: displayTitle(r.media_title ?? r.representative_title),
          files: normalizeFiles(r.files),
        }
      },
      // 按 media_id 批量反查 TMDB 片名 / 年份 / 海报（≤50 个，纯展示；后端失败的项 matched=false）
      async media(mediaIds: string[]): Promise<Record<string, DedupMediaInfo>> {
        const r = await P<{ items?: Record<string, DedupMediaInfo> }>('/groups/media', { media_ids: mediaIds })
        return r?.items ?? {}
      },
    },

    // ===== files =====
    files: {
      detail(fileId: string) {
        return G<GroupFile>(`/files/${encodeURIComponent(fileId)}`)
      },
      recommend(fileId: string, taskId?: string | null) {
        return P<FileRecommendResult>(
          `/files/${encodeURIComponent(fileId)}/recommend`,
          undefined,
          taskId ? { task_id: taskId } : undefined,
        )
      },
      async clean(
        fileId: string,
        options: { action?: CleanAction; local_action?: CleanLocalAction; target_dir?: string | number | null; task_id?: string | null } = {},
      ): Promise<CleanExecutionResult> {
        const plan = await P<CleanPlan>(`/files/${encodeURIComponent(fileId)}/clean`, {
          action: options.action ?? 'trash',
          local_action: options.local_action ?? 'quarantine',
          ...(options.target_dir !== undefined ? { target_dir: options.target_dir } : {}),
          ...(options.task_id !== undefined ? { task_id: options.task_id } : {}),
        })
        if (!plan.plan_id) throw new Error('清理计划创建失败：缺少 plan_id')
        const blockedCount = cleanPlanBlockedCount(plan, 1)
        if (blockedCount > 0) {
          throw new Error(`${blockedCount} 个文件无法清理，请刷新扫描结果`)
        }
        return P<CleanExecutionResult>('/clean/execute', { plan_id: plan.plan_id })
      },
      thumbnailUrl(fileId: string) {
        return `${PREFIX}/files/${encodeURIComponent(fileId)}/thumbnail`
      },
    },

    // ===== clean =====
    clean: {
      preview(body: CleanPlanRequest) {
        return P<CleanPlan>('/clean/preview', {
          ...body,
          local_action: body.local_action ?? 'quarantine',
        })
      },
      execute(body: { plan_id: string }) {
        return P<CleanExecutionResult>('/clean/execute', body)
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
      // 后端返回 { logs, total_count }；归一为 { items, total }。total 是截断前的条数。
      // range: 24h | 7d | 30d（不传 = 全部时间），result 可多选（重复键），limit 上限 200（services/dedup/api/monitor.py）
      async logs(params: { range?: MonitorLogRange; result?: MonitorLogResult[]; limit?: number }) {
        const r = await G<{ logs?: MonitorLog[]; total_count?: number }>('/monitor/logs', params)
        return { items: r.logs ?? [], total: r.total_count ?? 0 }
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

    // ===== sources =====
    sources: {
      cloud115Folders(parent?: string) {
        return G<{ items: Cloud115Folder[] }>(
          '/sources/115/folders',
          parent ? { parent } : undefined,
          { cacheMs: 120000 },
        )
      },
      cloud115DownPaths() {
        return G<{ items: string[] }>('/sources/115/downpaths')
      },
      embyLibraries() {
        return G<{ items: EmbyLibrary[] }>('/sources/emby/libraries', undefined, {
          cacheMs: 120000,
        })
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
      setActive(name: string) {
        // 后端契约：PUT /templates/active，name 在 body（services/dedup/api/templates.py）。
        return PUT<{ name?: string; display_name?: string; message?: string }>(
          '/templates/active',
          { name },
        )
      },
      remove(name: string) {
        return DEL<{ ok?: boolean }>(`/templates/${encodeURIComponent(name)}`)
      },
    },

    // ===== scan history =====
    history: {
      async list(params: { page?: number; page_size?: number; status?: 'completed' | 'failed' | 'cancelled' } = {}) {
        const r = await G<{ entries?: ScanHistoryEntry[] }>('/scan/history', params)
        return r?.entries ?? []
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
