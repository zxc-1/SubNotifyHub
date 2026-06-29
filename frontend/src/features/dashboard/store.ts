// features/dashboard/store.ts —— Dashboard 反应式状态
// 设计：每个 section 独立 loading/error/timestamp/data，便于卡片单独 skeleton/error 展示。

import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useAppStore } from '@/stores/app'
import { useWebSocket, type WSEvent } from '@/composables/useWebSocket'
import {
  useDashboardApi,
  type DashboardSection,
  type DashboardStats,
  type DashboardServices,
  type DashboardHotlist,
  type DashboardRecent,
  type DashboardChart,
  type DashboardHome,
  type ChartRange,
  type ServiceState,
} from './api'
import { AbortError } from '@/api/errors'

const RAPID_TASKS_CHANNEL = 'rapid.tasks'
const CRAWLER_TASKS_CHANNEL = 'crawler.tasks'
const HOTLIST_SNAPSHOTS_CHANNEL = 'hotlist.snapshots'
const DASHBOARD_HEALTH_CHANNEL = 'dashboard.health'

interface SectionState<T> {
  data: T | null
  loading: boolean
  error: string | null
  /** 数据时间戳（来自后端 envelope.timestamp 或本次完成时间） */
  ts: number | null
  partial: boolean
  degradedComponents: string[]
  traceId: string | null
}

function emptySection<T>(): SectionState<T> {
  return {
    data: null,
    loading: false,
    error: null,
    ts: null,
    partial: false,
    degradedComponents: [],
    traceId: null,
  }
}

function isAbort(err: unknown): boolean {
  return err instanceof AbortError
}

function describeError(err: unknown): string {
  if (err instanceof Error) return err.message
  return String(err)
}

function healthString(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function healthLatency(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? Math.max(0, Math.round(value)) : undefined
}

function healthServiceToUi(raw: unknown, notConfiguredLabel = '未配置'): ServiceState {
  const service = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {}
  const configured = Boolean(service.configured)
  const ok = Boolean(service.ok)
  const error = healthString(service.error)
  const latency = healthLatency(service.latency_ms)

  if (!configured) {
    return { ...service, configured: false, status: 'offline', detail: notConfiguredLabel }
  }
  if (ok) {
    return {
      ...service,
      configured: true,
      status: 'online',
      detail: latency != null && latency > 0 ? `OK ${latency}ms` : 'OK',
      ...(latency != null ? { latency_ms: latency } : {}),
    }
  }
  if (healthString(service.status) === 'unknown') {
    return { ...service, configured: true, status: 'warning', detail: '待检测' }
  }
  if (error === 'token_missing' || error === 'need_login' || error === 'login_required') {
    return { ...service, configured: true, status: 'warning', detail: '待授权' }
  }
  return { ...service, configured: true, status: 'offline', detail: error || '离线' }
}

function healthEventToServices(data: Record<string, unknown>): DashboardServices | null {
  const rawServices = data.services
  if (!rawServices || typeof rawServices !== 'object') return null
  const services = rawServices as Record<string, unknown>
  return {
    emby: healthServiceToUi(services.emby),
    telegram: {
      ...healthServiceToUi(services.telegram),
      mode: healthString(services.telegram && typeof services.telegram === 'object' ? (services.telegram as Record<string, unknown>).mode : ''),
    },
    cloud115: healthServiceToUi(services.cloud115, '未配置'),
    mediahelp: healthServiceToUi(services.mediahelp),
    updated_at: healthString(data.updated_at) || null,
  }
}

export const useDashboardStore = defineStore('dashboard', () => {
  const dashApi = useDashboardApi()
  const appStore = useAppStore()
  const ws = useWebSocket()

  const stats = ref<SectionState<DashboardStats>>(emptySection())
  const services = ref<SectionState<DashboardServices>>(emptySection())
  const hotlist = ref<SectionState<DashboardHotlist>>(emptySection())
  const recent = ref<SectionState<DashboardRecent>>(emptySection())
  const chart = ref<SectionState<DashboardChart>>(emptySection())
  const home = ref<SectionState<DashboardHome>>(emptySection())

  const chartRange = ref<ChartRange>('week')

  let _wsOffRapid: (() => void) | null = null
  let _wsOffCrawler: (() => void) | null = null
  let _wsOffHotlist: (() => void) | null = null
  let _wsOffHealth: (() => void) | null = null

  const isAnyLoading = computed(
    () =>
      stats.value.loading ||
      services.value.loading ||
      hotlist.value.loading ||
      recent.value.loading ||
      chart.value.loading ||
      home.value.loading,
  )

  async function runSection<T>(
    section: { value: SectionState<T> },
    loader: () => Promise<DashboardSection<T>>,
  ): Promise<void> {
    section.value = { ...section.value, loading: true, error: null }
    try {
      const r = await loader()
      section.value = {
        data: r.data,
        loading: false,
        error: null,
        ts: r.timestamp ? Date.parse(r.timestamp) || Date.now() : Date.now(),
        partial: Boolean(r.partial),
        degradedComponents: Array.isArray(r.degradedComponents) ? r.degradedComponents : [],
        traceId: r.traceId ?? null,
      }
    } catch (err) {
      if (isAbort(err)) {
        section.value = { ...section.value, loading: false }
        return
      }
      section.value = {
        ...section.value,
        loading: false,
        error: describeError(err),
      }
    }
  }

  async function refreshStats(opts: { refresh?: boolean } = {}): Promise<void> {
    await runSection(stats, () => dashApi.fetchStats(opts))
  }
  async function refreshServices(opts: { refresh?: boolean } = {}): Promise<void> {
    await runSection(services, () => dashApi.fetchServices(opts))
  }
  async function refreshHotlist(opts: { refresh?: boolean } = {}): Promise<void> {
    await runSection(hotlist, () => dashApi.fetchHotlist(opts))
  }
  async function refreshRecent(limit = 12, opts: { refresh?: boolean } = {}): Promise<void> {
    await runSection(recent, () => dashApi.fetchRecent(limit, opts))
  }
  async function refreshChart(
    range: ChartRange = chartRange.value,
    opts: { refresh?: boolean } = {},
  ): Promise<void> {
    chartRange.value = range
    await runSection(chart, () => dashApi.fetchChart(range, opts))
  }
  async function refreshHome(opts: { refresh?: boolean } = {}): Promise<void> {
    await runSection(home, () => dashApi.fetchHome(opts))
  }

  async function loadAll(opts: { refresh?: boolean } = {}): Promise<void> {
    await Promise.all([
      refreshStats(opts),
      refreshServices(opts),
      refreshHotlist(opts),
      refreshRecent(12, opts),
      refreshChart(chartRange.value, opts),
      refreshHome(opts),
    ])
    appStore.markSynced()
    startRealtimeUpdates()
  }

  function startRealtimeUpdates(): void {
    if (_wsOffRapid == null) {
      _wsOffRapid = ws.subscribe(RAPID_TASKS_CHANNEL, _onRapidTaskEvent)
    }
    if (_wsOffCrawler == null) {
      _wsOffCrawler = ws.subscribe(CRAWLER_TASKS_CHANNEL, _onCrawlerTaskEvent)
    }
    if (_wsOffHotlist == null) {
      _wsOffHotlist = ws.subscribe(HOTLIST_SNAPSHOTS_CHANNEL, _onHotlistSnapshotEvent)
    }
    if (_wsOffHealth == null) {
      _wsOffHealth = ws.subscribe(DASHBOARD_HEALTH_CHANNEL, _onHealthEvent)
    }
  }

  function stopRealtimeUpdates(): void {
    if (_wsOffRapid != null) {
      _wsOffRapid()
      _wsOffRapid = null
    }
    if (_wsOffCrawler != null) {
      _wsOffCrawler()
      _wsOffCrawler = null
    }
    if (_wsOffHotlist != null) {
      _wsOffHotlist()
      _wsOffHotlist = null
    }
    if (_wsOffHealth != null) {
      _wsOffHealth()
      _wsOffHealth = null
    }
  }

  function _onRapidTaskEvent(_evt: WSEvent): void {
    // Rapid 任务变更：刷新 stats（任务计数）和 recent（最近活动）
    void refreshStats({ refresh: true })
    void refreshRecent(12, { refresh: true })
  }

  function _onCrawlerTaskEvent(_evt: WSEvent): void {
    // Crawler 任务变更：刷新 stats（任务计数）和 recent（最近活动）
    void refreshStats({ refresh: true })
    void refreshRecent(12, { refresh: true })
  }

  function _onHotlistSnapshotEvent(_evt: WSEvent): void {
    // Hotlist 快照更新：刷新 hotlist section
    void refreshHotlist({ refresh: true })
  }

  function _onHealthEvent(evt: WSEvent): void {
    const data = healthEventToServices(evt.data)
    if (data == null) return
    const degraded = Object.entries(data)
      .filter(([name, value]) => {
        if (name === 'updated_at' || !value || typeof value !== 'object') return false
        const service = value as ServiceState
        return Boolean(service.configured) && service.status !== 'online'
      })
      .map(([name]) => name)

    services.value = {
      data,
      loading: false,
      error: null,
      ts: evt.ts ? Number(evt.ts) : Date.now(),
      partial: degraded.length > 0,
      degradedComponents: degraded,
      traceId: null,
    }
  }

  function setChartRange(range: ChartRange): void {
    if (range === chartRange.value) return
    void refreshChart(range)
  }

  // 全局 ⌘R / 顶部刷新按钮触发
  const offRefresh = appStore.onRefresh(() => {
    void loadAll({ refresh: true })
  })

  function dispose(): void {
    stopRealtimeUpdates()
    offRefresh()
  }

  return {
    stats,
    services,
    hotlist,
    recent,
    chart,
    home,
    chartRange,
    isAnyLoading,
    loadAll,
    refreshStats,
    refreshServices,
    refreshHotlist,
    refreshRecent,
    refreshChart,
    refreshHome,
    setChartRange,
    dispose,
  }
})
