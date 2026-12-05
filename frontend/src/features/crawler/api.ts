// features/crawler/api.ts —— admin_crawler API 薄封装
// 后端：admin/routes_crawler_api.py（挂在 /admin/crawler/api 下）
// envelope：标准 { success, data, error?, timestamp, trace_id }

import { useApi } from '@/composables/useApi'
import { ApiError } from '@/api/errors'
import type { SearchProvider } from './searchProviders'

const PREFIX = '/admin/crawler/api'
const DEDUP_PREFIX = '/admin/api/dedup'
const POSTER_WALL_CACHE_TTL_MS = 5 * 60 * 1000
const CLOUD115_BROWSER_CACHE_TTL_MS = 2 * 60 * 1000

/** PosterQuery → 请求参数（省略默认值：offset=0/limit 缺省/all 类空筛选不发）。 */
function buildPosterParams(query: PosterQuery): Record<string, unknown> {
  const params: Record<string, unknown> = {}
  if (query.offset) params.offset = query.offset
  if (query.limit) params.limit = query.limit
  const q = (query.q ?? '').trim()
  if (q) params.q = q
  const section = (query.section ?? '').trim()
  if (section) params.section = section
  if (query.emby && query.emby !== 'all') params.emby = query.emby
  if (query.range && query.range !== 'all') params.range = query.range
  return params
}

/** 大文件导入上传专用长超时：40 万行 + 一致性备份耗时以分钟计。 */
export const IMPORT_TIMEOUT_MS = 15 * 60 * 1000

/** CD2「测试连接」：CloudAPI 先登录再读目录，各最多 10 秒（integrations/cd2_transport.py），默认 15 秒不够。 */
export const CD2_TEST_TIMEOUT_MS = 30_000

/**
 * 立即运行：后端同步跑完 run-once 才返回，预算是 CRAWLER_RUN_ONCE_MAX_SECONDS（默认 120 秒），
 * 预算只在作业之间检查，最后一个作业会跑完。超过这里仍没返回时由 store 按「仍在后台运行」处理。
 */
export const TASK_RUN_TIMEOUT_MS = 180 * 1000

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

// ============ 类型 ============

export type PosterStatus = 'new' | 'delivered' | 'queued' | 'failed' | string

/** 第三方资料补全状态（派生值，前端只见派生值） */
export type ExternalMetaStatus = 'fresh' | 'stale' | 'missing' | 'failed' | 'refreshing' | string

/** 同番号候选评分项（BFF 内部键保持 snake_case） */
export interface RankedPosterCandidate {
  article_id?: string
  item_id?: string
  score: number
  title: string
  number?: string
  source?: string
  size?: number | null
  emby?: boolean
  status?: string
  reasons?: string[]
  [key: string]: unknown
}

/** 详情候选评分聚合 */
export interface PosterRankInfo {
  groupKey: string
  bestArticleId: string
  candidates: RankedPosterCandidate[]
  [key: string]: unknown
}

/** 第三方影片资料（补全本地缺失字段，camelCase 合同） */
export interface ExternalMeta {
  status: ExternalMetaStatus
  provider?: string
  refreshSource?: 'auto' | 'manual'
  title?: string
  releaseDate?: string
  runtime?: string
  director?: string
  studio?: string
  label?: string
  series?: string
  actors?: string[]
  tags?: string[]
  coverUrl?: string
  previewUrls?: string[]
  providerUrl?: string
  summary?: string
  rating?: number | null
  fetchedAt?: string
  expiresAt?: string
  errorMessage?: string
  lastRefreshError?: string
  sampleVideoUrl?: string
  [key: string]: unknown
}

/** 刷新第三方资料的返回：至少带最新 externalMeta（后端 envelope 已 unwrap） */
export interface ExternalMetaRefreshResult {
  externalMeta?: ExternalMeta
  status?: ExternalMetaStatus
  [key: string]: unknown
}

export interface ExternalMetaRefreshOptions {
  force?: boolean
  provider?: string
}

export interface Poster {
  id: number | string
  tid?: number | string
  title: string
  cover: string
  link?: string
  source: string
  section?: string
  status?: PosterStatus
  ts: number
  desc?: string
  tags?: string[]
  number?: string
  emby?: boolean
  rank?: PosterRankInfo
  externalMetaStatus?: ExternalMetaStatus
  [key: string]: unknown
}

/** 海报墙服务端筛选/分页入参（全部服务端，翻页只取一页）。 */
export interface PosterQuery {
  offset?: number
  limit?: number
  q?: string
  section?: string
  emby?: 'all' | 'in' | 'out'
  range?: 'all' | '24h' | '7d'
}

/** 海报墙一页结果：items 是当前页，total 是当前筛选下的全库命中数。 */
export interface PosterPage {
  items: Poster[]
  total: number
  offset: number
  limit: number
}

export interface PosterDetail extends Poster {
  desc?: string
  tags?: string[]
  link?: string
  previewUrls?: string[]
  externalMeta?: ExternalMeta
}

export interface DeliverResult {
  queued: boolean
  /** 已存在的任务：可能正在执行，也可能已经成功完成。 */
  already?: boolean
  /** 失败任务被重新放回队列时为 true。 */
  requeued?: boolean
  task_id?: string
  status?: string
  deliver_to?: string
  provider?: string
  mode?: DeliveryMode
  requested_article_id?: string
  selected_article_id?: string
  target?: Record<string, unknown>
  /** 兼容旧 BFF/代理仍把状态放在 result 下的响应。 */
  result?: Record<string, unknown>
  [key: string]: unknown
}

export type DeliveryMode = 'auto' | 'explicit'

export interface DeliverRequest {
  mode: DeliveryMode
  selected_article_id?: string
}

export type TaskFreq = 'manual' | 'hourly' | 'daily' | 'weekly' | string
export type TaskHealth = 'success' | 'ready' | 'running' | 'failed' | 'idle' | ''
/** 最近一次运行的原始状态（run_view_service._ACTIVE/_TERMINAL_*；never = 启用后从未运行） */
export type TaskRunStatus =
  | TaskHealth
  | 'never'
  | 'pending'
  | 'queued'
  | 'done'
  | 'completed'
  | 'error'
  | 'cancelled'
  | 'timeout'

export interface Task {
  id: string
  name: string
  enabled: boolean
  sources: string[]
  sections: string[]
  keywords?: string[]
  freq: TaskFreq
  lastRun?: number
  lastOk?: boolean
  lastCount?: number
  healthStatus?: TaskHealth
  runStatus?: TaskRunStatus
  spark?: number[]
  page_limit?: number
  [key: string]: unknown
}

export interface TaskUpsertInput extends Partial<Task> {
  name: string
}

export interface TaskRunResult {
  got: number
  task?: Task
  /** 这一轮 run 的状态；running 表示立即运行返回时还没跑完（剩下的作业在后台 worker 手里，或没人接着跑） */
  run_status?: string
  /** 有后台采集 worker 接着跑剩下的作业；false 时要等采集服务运行 */
  workers_active?: boolean
  [key: string]: unknown
}

export interface SourceMeta {
  id: string
  label: string
  sections?: string[]
  supports_page_limit?: boolean
  default_page_limit?: number
  max_page_limit?: number
  [key: string]: unknown
}

export interface CrawlerMeta {
  sources: SourceMeta[]
  sections_by_source?: Record<string, string[]>
  defaults?: { source?: string; [key: string]: unknown }
  [key: string]: unknown
}

export type DashRange = 'day' | 'week' | 'month'

export interface DashSection {
  name: string
  source?: string
  value: number
  color?: string
}

export interface DashDailyPoint {
  date: string
  total: number
  by_source?: Record<string, number>
}

/** 正在运行的抓取（run_view_service.build_live_run_payload）；progress_text 为「已完成作业 / 总作业」 */
export interface LiveRun {
  plan_id?: string
  plan_name?: string
  source?: string
  section?: string
  progress_text?: string
  progress_pct?: number
  /** 以下来自 run 汇总（每个作业结束时刷新）；旧后端没有这些字段 */
  jobs_total?: number
  jobs_running?: number
  jobs_failed?: number
  /** 本次已入库条数 */
  saved?: number
  /** run 开始时间（毫秒，UTC） */
  started_ms?: number | null
  [key: string]: unknown
}

/** GET /task-dash/live：正在跑的 run + 排队等着跑的手动运行个数（不含正在跑的那个） */
export interface LiveSnapshot {
  live_run: LiveRun | null
  queued: number
}

export interface DashboardData {
  range?: DashRange
  rhythm?: number[]
  live_run?: LiveRun | null
  sections: DashSection[]
  daily: DashDailyPoint[]
  [key: string]: unknown
}

export interface SectionStockItem {
  name: string
  value: number
  color?: string
}

export interface CrawlerSettings {
  /** 外部站搜索 provider 列表（可配置化，见 searchProviders.ts 单一来源） */
  searchProviders?: SearchProvider[]
  [key: string]: unknown
}

export interface Cloud115DownpathItem {
  cid: number
  name: string
  selected?: boolean
}

export interface Cloud115DownpathsData {
  folders: Cloud115DownpathItem[]
}

export interface Cloud115FolderItem {
  cid: number
  name: string
}

export interface Cloud115FoldersData {
  cid: number
  offset: number
  limit: number
  total?: number | null
  folders: Cloud115FolderItem[]
}

// ============ 导入向导（NSFW 数据导入）合同 ============
// 字段名保持后端 snake_case，避免与 externalMeta 的 camelCase 混用。

export interface ImportIssue {
  row?: number
  code: string
  message: string
  field?: string
  source?: string
  tid?: string | number
}

export interface ImportPreview {
  import_id: string
  file_name: string
  file_type: 'sqlite' | 'csv'
  file_size: number
  file_sha256: string
  expires_at: string
  source_rows: number
  valid_rows: number
  invalid_rows: number
  insert_rows: number
  update_rows: number
  skip_rows: number
  stale_rows: number
  // 已在库里、但缺 article_flags 行的数目（写入会补上）。旧后端不报：那时新增 / 更新都是 0 也照样备份再写
  flags_missing_rows?: number
  conflict_rows: number
  duplicate_identity_rows: number
  duplicate_source_magnet_groups: number
  current_article_rows: number
  sources: Record<string, number>
  warnings: ImportIssue[]
  errors: ImportIssue[]
  truncated_errors: boolean
}

export interface ImportApplyResult {
  applied: true
  import_id: string
  source_rows: number
  insert_rows: number
  update_rows: number
  skip_rows: number
  stale_rows: number
  conflict_rows: number
  invalid_rows: number
  duplicate_identity_rows: number
  backup_id: string
  backup_name: string
  sources: Record<string, number>
  warnings: ImportIssue[]
}

export type ImportJobStatus = 'queued' | 'running' | 'succeeded' | 'failed'
// analyzing：读完源文件后跑批量分类 SQL 的阶段。preview job 用它出统计；apply job 在写事务里
// 用它算要写什么，之后才进 backup / committing（没有要写的就直接结束）。
export type ImportJobPhase =
  | 'reading'
  | 'analyzing'
  | 'backup'
  | 'committing'
  | 'done'
  | 'failed'
  | null

// preview job 与 apply job 共用同一 ImportJob 与轮询端点，靠 kind 区分终态载荷：
// preview -> job.preview（分类统计），apply -> job.result（写入结果）。
export type ImportJobKind = 'preview' | 'apply'

export interface ImportJob {
  job_id: string
  import_id: string
  status: ImportJobStatus
  phase: ImportJobPhase
  progress_rows: number
  total_rows: number | null
  started_at: string | null
  finished_at: string | null
  kind?: ImportJobKind
  result: ImportApplyResult | null
  // preview-kind job 成功时的分类统计终态；apply-kind job 恒为 null。
  preview?: ImportPreview | null
  error: ImportIssue | null
}

export interface ImportPreviewOptions {
  onProgress?: (loaded: number, total: number | null) => void
  signal?: AbortSignal
}

// ============ 主 API 工厂 ============

export function useCrawlerApi() {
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
    opts?: { cacheMs?: number; signal?: AbortSignal },
  ): Promise<T> =>
    unwrap<T>(await api.get<unknown>(`${PREFIX}${path}` + qs(params), undefined, opts))
  const GDedup = async <T>(
    path: string,
    params?: Record<string, unknown>,
    opts?: { cacheMs?: number },
  ): Promise<T> =>
    unwrap<T>(await api.get<unknown>(`${DEDUP_PREFIX}${path}` + qs(params), undefined, opts))
  const P = async <T>(path: string, body?: unknown, params?: Record<string, unknown>): Promise<T> =>
    unwrap<T>(await api.post<unknown>(`${PREFIX}${path}` + qs(params), body))

  return {
    meta() {
      return G<CrawlerMeta>('/meta', undefined, { cacheMs: 300000 })
    },
    posters: {
      list(query: PosterQuery = {}, opts: { signal?: AbortSignal } = {}) {
        const params = buildPosterParams(query)
        return G<PosterPage>('/posters', params, {
          cacheMs: POSTER_WALL_CACHE_TTL_MS,
          signal: opts.signal,
        })
      },
      refresh(query: PosterQuery = {}) {
        const params = buildPosterParams(query)
        return P<PosterPage>('/posters/refresh', null, params)
      },
      // 全库 DISTINCT 板块（动态派生，非配置硬编码），供板块筛选下拉使用。
      sections() {
        return G<string[]>('/posters/sections', undefined, { cacheMs: POSTER_WALL_CACHE_TTL_MS })
      },
      deliver(id: number | string, request: DeliverRequest = { mode: 'auto' }) {
        return P<DeliverResult>('/posters/deliver', request, { id })
      },
      detail(id: number | string) {
        return G<PosterDetail>(`/posters/${encodeURIComponent(String(id))}`)
      },
      refreshExternalMeta(id: number | string, options: ExternalMetaRefreshOptions = {}) {
        const params: Record<string, unknown> = {}
        if (typeof options.force === 'boolean') params.force = options.force
        const provider = String(options.provider ?? '').trim()
        if (provider) params.provider = provider
        return P<ExternalMetaRefreshResult>(
          `/posters/${encodeURIComponent(String(id))}/external-meta/refresh`,
          undefined,
          params,
        )
      },
      coverUrl(id: number | string): string {
        return `${PREFIX}/posters/${encodeURIComponent(String(id))}/cover`
      },
      // 导入成功后清理海报墙 GET 缓存，避免后续普通 loadPosters() 在 TTL 内回退旧列表。
      clearCache() {
        api.clearCache(`${PREFIX}/posters`)
      },
    },
    tasks: {
      list() {
        return G<Task[]>('/tasks')
      },
      upsert(payload: TaskUpsertInput) {
        return P<Task>('/tasks/upsert', payload)
      },
      remove(id: string) {
        return P<{ ok?: boolean }>('/tasks/remove', null, { id })
      },
      toggle(id: string, enabled: boolean) {
        return P<{ ok?: boolean }>('/tasks/toggle', null, { id, enabled })
      },
      async run(id: string) {
        return unwrap<TaskRunResult>(await api.post<unknown>(`${PREFIX}/tasks/run` + qs({ id }), null, { timeoutMs: TASK_RUN_TIMEOUT_MS }))
      },
    },
    dash: {
      get(range: DashRange = 'day') {
        return G<DashboardData>('/task-dash', { range })
      },
      // 「正在抓取」轮询：只查正在跑的 run 和排队个数，不重算整份仪表盘
      live() {
        return G<LiveSnapshot>('/task-dash/live')
      },
    },
    stats: {
      sectionStock(source = 'sehuatang') {
        return G<SectionStockItem[]>('/stats/section-stock', { source }, { cacheMs: 60000 })
      },
    },
    settings: {
      load() {
        return G<CrawlerSettings>('/settings')
      },
      save(payload: CrawlerSettings) {
        return P<CrawlerSettings>('/settings', payload)
      },
      async testCd2(payload: Record<string, unknown> = {}) {
        return unwrap<{ ok?: boolean; message?: string }>(
          await api.post<unknown>(`${PREFIX}/settings/test-cd2`, payload, {
            timeoutMs: CD2_TEST_TIMEOUT_MS,
          }),
        )
      },
    },
    sources: {
      cloud115Downpaths() {
        return GDedup<Cloud115DownpathsData>('/sources/115/downpaths', undefined, {
          cacheMs: CLOUD115_BROWSER_CACHE_TTL_MS,
        })
      },
      cloud115Folders(cid: number, options: { offset?: number; limit?: number } = {}) {
        return GDedup<Cloud115FoldersData>(
          '/sources/115/folders',
          {
            cid,
            offset: options.offset ?? 0,
            limit: options.limit ?? 200,
          },
          { cacheMs: CLOUD115_BROWSER_CACHE_TTL_MS },
        )
      },
    },
    imports: {
      // 大文件上传：底层走 ApiClient 受控 XHR helper，保留 CSRF/401/错误类型语义并暴露上传进度。
      // helper 已返回 unwrap 后的 data，故此处不再 unwrap。
      // 上传完成不再同步返回 ImportPreview：后端落盘 + 入队 preview job，立即返回 queued ImportJob；
      // 分类统计在 job succeeded 后的 job.preview，前端复用 jobStatus 轮询。
      preview(file: File, options?: ImportPreviewOptions): Promise<ImportJob> {
        const form = new FormData()
        form.append('file', file, file.name)
        return api.uploadFormWithProgress<ImportJob>(`${PREFIX}/import/preview`, form, {
          timeoutMs: IMPORT_TIMEOUT_MS,
          onProgress: options?.onProgress,
          signal: options?.signal,
        })
      },
      // apply 只提交 import_id + confirm（短请求），立即返回完整 queued ImportJob，不二次上传文件。
      apply(input: { import_id: string; confirm: true }): Promise<ImportJob> {
        return P<ImportJob>('/import/apply', input)
      },
      // 轮询 job 状态，前端用 setInterval 定时调用直到 status 进终态。
      jobStatus(jobId: string): Promise<ImportJob> {
        return G<ImportJob>(`/import/jobs/${encodeURIComponent(jobId)}`)
      },
      // 当前进行中的导入 job（queued/running），供切页返回/刷新后 rehydrate：
      // 丢了 job_id 也能重新接上正在跑的导入进度。无活跃 job 时 active=false。
      active(): Promise<{ active: boolean; job: ImportJob | null }> {
        return G<{ active: boolean; job: ImportJob | null }>('/import/jobs/active')
      },
    },
  }
}

export type CrawlerApi = ReturnType<typeof useCrawlerApi>
