// features/crawler/api.ts —— admin_crawler API 薄封装
// 后端：admin/routes_crawler_api.py（挂在 /admin/crawler/api 下）
// envelope：标准 { success, data, error?, timestamp, trace_id }

import { useApi } from '@/composables/useApi'
import { ApiError } from '@/api/errors'

const PREFIX = '/admin/crawler/api'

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
  [key: string]: unknown
}

export interface PosterDetail extends Poster {
  desc?: string
  tags?: string[]
  link?: string
}

export interface DeliverResult {
  queued: boolean
  deliver_to?: string
  [key: string]: unknown
}

export type TaskFreq = 'manual' | 'hourly' | 'daily' | 'weekly' | string
export type TaskHealth = 'success' | 'ready' | 'running' | 'failed' | 'idle' | ''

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
  runStatus?: TaskHealth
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

export interface DashboardData {
  range?: DashRange
  rhythm?: number[]
  live_run?: unknown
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
  [key: string]: unknown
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
    opts?: { cacheMs?: number },
  ): Promise<T> =>
    unwrap<T>(await api.get<unknown>(`${PREFIX}${path}` + qs(params), undefined, opts))
  const P = async <T>(path: string, body?: unknown, params?: Record<string, unknown>): Promise<T> =>
    unwrap<T>(await api.post<unknown>(`${PREFIX}${path}` + qs(params), body))

  return {
    meta() {
      return G<CrawlerMeta>('/meta', undefined, { cacheMs: 300000 })
    },
    posters: {
      list() {
        return G<Poster[]>('/posters')
      },
      refresh() {
        return P<Poster[]>('/posters/refresh')
      },
      deliver(id: number | string) {
        return P<DeliverResult>('/posters/deliver', null, { id })
      },
      detail(id: number | string) {
        return G<PosterDetail>(`/posters/${encodeURIComponent(String(id))}`)
      },
      coverUrl(id: number | string): string {
        return `${PREFIX}/posters/${encodeURIComponent(String(id))}/cover`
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
      run(id: string) {
        return P<TaskRunResult>('/tasks/run', null, { id })
      },
    },
    dash: {
      get(range: DashRange = 'day') {
        return G<DashboardData>('/task-dash', { range })
      },
    },
    stats: {
      sectionStock(source = 'sht') {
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
      test115(cookie = '') {
        return P<{ ok?: boolean; message?: string }>('/settings/test-115', { cookie })
      },
      testCd2(payload: Record<string, unknown> = {}) {
        return P<{ ok?: boolean; message?: string }>('/settings/test-cd2', payload)
      },
    },
  }
}

export type CrawlerApi = ReturnType<typeof useCrawlerApi>
