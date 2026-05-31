// features/dashboard/api.ts —— Dashboard API 薄封装
// 后端契约：admin/routes_dashboard_api.py
//   GET /admin/api/dashboard/stats     -> envelope { data: DashboardStats }
//   GET /admin/api/dashboard/services  -> envelope { data: DashboardServices }
//   GET /admin/api/dashboard/hotlist   -> envelope { data: { subscriptions, total_count } }
//   GET /admin/api/dashboard/recent    -> 原始 { ok, source, items }（被 envelope 中间件包成 envelope）
//   GET /admin/api/dashboard/chart     -> envelope { data: ChartData }
//
// envelope 拆包由 api/client.ts:unwrapEnvelope 统一处理，前端拿到的就是裸 data。
// 注意：后端 _success_response 顶层带 partial/degraded_components，但
// core/middleware/response_envelope.py 在标准化时只保留 success/data/error/timestamp/trace_id，
// 这两个字段在中间件层就丢了，没有任何 UI 消费方。

import { useApi } from '@/composables/useApi'

const DASHBOARD_PREFIX = '/admin/api/dashboard'
const CACHE_TTL_MS = 5 * 60 * 1000

export interface WeeklyBreakdown {
  movie: number
  series: number
  other: number
  total: number
}

export interface DashboardStats {
  media_total: number
  weekly_additions: number
  hotlist_count: number
  active_lists: number
  pending_count: number
  /** 后端目前未稳定暴露；缺失时饼图按空态展示 */
  weekly_breakdown?: WeeklyBreakdown
}

export interface ServiceState {
  name?: string
  status: 'online' | 'offline' | 'warning'
  detail?: string
  configured?: boolean
  latency_ms?: number
  error?: string
  mode?: string
  [key: string]: unknown
}

export interface DashboardServices {
  emby: ServiceState
  telegram: ServiceState
  cloud115: ServiceState
  mediahelp: ServiceState
  updated_at: string | null
}

export interface HotlistSubscription {
  list_key: string
  list_name: string
  item_count: number
}

export interface DashboardHotlist {
  subscriptions: HotlistSubscription[]
  total_count: number
}

export interface RecentItem {
  display_title?: string
  display_meta_line?: string
  web_cover_url?: string
  poster_url?: string
  cover_url?: string
  detail_url?: string
  adult_detail_url?: string
  is_adult?: boolean
  media_type?: string
  text?: string
  meta?: string
  added_at?: string
  id?: string | number
  tmdb_id?: string | number
  [key: string]: unknown
}

export interface DashboardRecent {
  ok: boolean
  source: 'emby' | 'store' | 'none'
  items: RecentItem[]
}

export type ChartRange = 'week' | 'month'

export interface DashboardChart {
  labels: string[]
  values: number[]
  range: ChartRange
  total: number
}

export interface FeaturedPick {
  name: string
  desc: string
}

export interface UpcomingItem {
  name: string
  time_label: string
  is_today: boolean
}

export interface WatchingItem {
  name: string
  progress: number
  ep_label: string
}

export interface PushItem {
  text: string
  ago: string
}

export interface DashboardHome {
  featured_pick: FeaturedPick
  upcoming_items: UpcomingItem[]
  watching_items: WatchingItem[]
  push_items: PushItem[]
  poster_wall_urls: string[]
}

interface SuccessEnvelope<T> {
  success: true
  data: T
  timestamp: string
  trace_id?: string
}

interface ErrorEnvelope {
  success: false
  error: { code: string; message: string }
  timestamp?: string
  trace_id?: string
}

export interface DashboardSection<T> {
  data: T
  timestamp: string | null
}

function isEnvelope(raw: unknown): raw is SuccessEnvelope<unknown> | ErrorEnvelope {
  return (
    typeof raw === 'object' &&
    raw !== null &&
    'success' in raw &&
    typeof (raw as { success: unknown }).success === 'boolean'
  )
}

// 经 api/client.ts:unwrapEnvelope 后，成功体已被剥成裸 data；这里仅在裸 data 仍是 envelope
// 形态（极少见的兜底情况，比如某些 endpoint 自己返回 envelope dict）时再剥一次。
function takeData<T>(raw: unknown): DashboardSection<T> {
  if (isEnvelope(raw) && raw.success) {
    const env = raw as SuccessEnvelope<T>
    return { data: env.data, timestamp: env.timestamp ?? null }
  }
  return { data: raw as T, timestamp: null }
}

export function useDashboardApi() {
  const api = useApi()

  return {
    async fetchStats(opts: { refresh?: boolean } = {}): Promise<DashboardSection<DashboardStats>> {
      const raw = await api.get<unknown>(`${DASHBOARD_PREFIX}/stats`, undefined, {
        cacheMs: CACHE_TTL_MS,
        noCache: !!opts.refresh,
      })
      return takeData<DashboardStats>(raw)
    },

    async fetchServices(
      opts: { refresh?: boolean } = {},
    ): Promise<DashboardSection<DashboardServices>> {
      const params = opts.refresh ? { refresh: 1 } : undefined
      const raw = await api.get<unknown>(`${DASHBOARD_PREFIX}/services`, params, {
        cacheMs: CACHE_TTL_MS,
        noCache: !!opts.refresh,
      })
      return takeData<DashboardServices>(raw)
    },

    async fetchHotlist(
      opts: { refresh?: boolean } = {},
    ): Promise<DashboardSection<DashboardHotlist>> {
      const raw = await api.get<unknown>(`${DASHBOARD_PREFIX}/hotlist`, undefined, {
        cacheMs: CACHE_TTL_MS,
        noCache: !!opts.refresh,
      })
      return takeData<DashboardHotlist>(raw)
    },

    async fetchRecent(
      limit = 12,
      opts: { refresh?: boolean } = {},
    ): Promise<DashboardSection<DashboardRecent>> {
      const raw = await api.get<unknown>(
        `${DASHBOARD_PREFIX}/recent`,
        { limit },
        { cacheMs: CACHE_TTL_MS, noCache: !!opts.refresh },
      )
      return takeData<DashboardRecent>(raw)
    },

    async fetchChart(
      range: ChartRange = 'week',
      opts: { refresh?: boolean } = {},
    ): Promise<DashboardSection<DashboardChart>> {
      const raw = await api.get<unknown>(
        `${DASHBOARD_PREFIX}/chart`,
        { range },
        { cacheMs: CACHE_TTL_MS, noCache: !!opts.refresh },
      )
      return takeData<DashboardChart>(raw)
    },

    async fetchHome(opts: { refresh?: boolean } = {}): Promise<DashboardSection<DashboardHome>> {
      const raw = await api.get<unknown>(`${DASHBOARD_PREFIX}/home`, undefined, {
        cacheMs: CACHE_TTL_MS,
        noCache: !!opts.refresh,
      })
      return takeData<DashboardHome>(raw)
    },

    clearCache(): void {
      api.clearCache(`${DASHBOARD_PREFIX}/`)
    },
  }
}

export type DashboardApi = ReturnType<typeof useDashboardApi>
