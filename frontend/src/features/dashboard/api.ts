// features/dashboard/api.ts —— Dashboard API 薄封装
// 后端契约：admin/routes_dashboard_api.py
//   GET /admin/api/dashboard/stats     -> envelope { data: DashboardStats }
//   GET /admin/api/dashboard/services  -> envelope { data: DashboardServices }
//   GET /admin/api/dashboard/hotlist   -> envelope { data: { subscriptions, total_count } }
//   GET /admin/api/dashboard/recent    -> 原始 { ok, source, items }（被 envelope 中间件包成 envelope）
//   GET /admin/api/dashboard/chart     -> envelope { data: ChartData }
//
import { useApi } from '@/composables/useApi'
import type { ApiEnvelope } from '@/api/client'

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
  /** 状态下面的第二行（小字），例如媒体后端的「定时 3 分钟前运行过」 */
  note?: string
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
  episode_label?: string
  episode_count?: number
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
  // 可选竖版海报 URL：后端补字段即自动渲染缩略图，缺省时前端优雅降级（不渲染海报位）
  poster?: string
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

export interface DashboardSection<T> {
  data: T
  timestamp: string | null
  partial: boolean
  degradedComponents: string[]
  traceId: string | null
}

function takeEnvelope<T>(env: ApiEnvelope<T>): DashboardSection<T> {
  return {
    data: env.data as T,
    timestamp: env.timestamp ?? null,
    partial: Boolean(env.partial),
    degradedComponents: Array.isArray(env.degraded_components)
      ? env.degraded_components.map((item) => String(item))
      : [],
    traceId: env.trace_id ?? null,
  }
}

export function useDashboardApi() {
  const api = useApi()

  return {
    async fetchStats(opts: { refresh?: boolean } = {}): Promise<DashboardSection<DashboardStats>> {
      const raw = await api.getEnvelope<DashboardStats>(`${DASHBOARD_PREFIX}/stats`, undefined, {
        cacheMs: CACHE_TTL_MS,
        noCache: !!opts.refresh,
      })
      return takeEnvelope<DashboardStats>(raw)
    },

    async fetchServices(
      opts: { refresh?: boolean } = {},
    ): Promise<DashboardSection<DashboardServices>> {
      const params = opts.refresh ? { refresh: 1 } : undefined
      const raw = await api.getEnvelope<DashboardServices>(
        `${DASHBOARD_PREFIX}/services`,
        params,
        opts.refresh ? { noCache: true } : undefined,
      )
      return takeEnvelope<DashboardServices>(raw)
    },

    async fetchHotlist(
      opts: { refresh?: boolean } = {},
    ): Promise<DashboardSection<DashboardHotlist>> {
      const raw = await api.getEnvelope<DashboardHotlist>(
        `${DASHBOARD_PREFIX}/hotlist`,
        undefined,
        {
          cacheMs: CACHE_TTL_MS,
          noCache: !!opts.refresh,
        },
      )
      return takeEnvelope<DashboardHotlist>(raw)
    },

    async fetchRecent(
      limit = 12,
      opts: { refresh?: boolean } = {},
    ): Promise<DashboardSection<DashboardRecent>> {
      const raw = await api.getEnvelope<DashboardRecent>(
        `${DASHBOARD_PREFIX}/recent`,
        { limit },
        { cacheMs: CACHE_TTL_MS, noCache: !!opts.refresh },
      )
      return takeEnvelope<DashboardRecent>(raw)
    },

    async fetchChart(
      range: ChartRange = 'week',
      opts: { refresh?: boolean } = {},
    ): Promise<DashboardSection<DashboardChart>> {
      const raw = await api.getEnvelope<DashboardChart>(
        `${DASHBOARD_PREFIX}/chart`,
        { range },
        { cacheMs: CACHE_TTL_MS, noCache: !!opts.refresh },
      )
      return takeEnvelope<DashboardChart>(raw)
    },

    async fetchHome(opts: { refresh?: boolean } = {}): Promise<DashboardSection<DashboardHome>> {
      const raw = await api.getEnvelope<DashboardHome>(`${DASHBOARD_PREFIX}/home`, undefined, {
        cacheMs: CACHE_TTL_MS,
        noCache: !!opts.refresh,
      })
      return takeEnvelope<DashboardHome>(raw)
    },

    clearCache(): void {
      api.clearCache(`${DASHBOARD_PREFIX}/`)
    },
  }
}

export type DashboardApi = ReturnType<typeof useDashboardApi>
