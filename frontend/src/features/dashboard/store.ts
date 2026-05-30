// features/dashboard/store.ts —— Dashboard 反应式状态
// 设计：每个 section 独立 loading/error/timestamp/data，便于卡片单独 skeleton/error 展示。

import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useAppStore } from '@/stores/app'
import {
  useDashboardApi,
  type DashboardStats,
  type DashboardServices,
  type DashboardHotlist,
  type DashboardRecent,
  type DashboardChart,
  type DashboardHome,
  type ChartRange,
} from './api'
import { AbortError } from '@/api/errors'

interface SectionState<T> {
  data: T | null
  loading: boolean
  error: string | null
  /** 数据时间戳（来自后端 envelope.timestamp 或本次完成时间） */
  ts: number | null
  partial: boolean
  degraded: string[]
}

function emptySection<T>(): SectionState<T> {
  return { data: null, loading: false, error: null, ts: null, partial: false, degraded: [] }
}

function isAbort(err: unknown): boolean {
  return err instanceof AbortError
}

function describeError(err: unknown): string {
  if (err instanceof Error) return err.message
  return String(err)
}

export const useDashboardStore = defineStore('dashboard', () => {
  const dashApi = useDashboardApi()
  const appStore = useAppStore()

  const stats = ref<SectionState<DashboardStats>>(emptySection())
  const services = ref<SectionState<DashboardServices>>(emptySection())
  const hotlist = ref<SectionState<DashboardHotlist>>(emptySection())
  const recent = ref<SectionState<DashboardRecent>>(emptySection())
  const chart = ref<SectionState<DashboardChart>>(emptySection())
  const home = ref<SectionState<DashboardHome>>(emptySection())

  const chartRange = ref<ChartRange>('week')

  const anyDegraded = computed(() => {
    const all = [
      ...stats.value.degraded,
      ...services.value.degraded,
      ...hotlist.value.degraded,
      ...recent.value.degraded,
      ...chart.value.degraded,
      ...home.value.degraded,
    ]
    return Array.from(new Set(all))
  })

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
    loader: () => Promise<{
      data: T
      partial: boolean
      degraded: string[]
      timestamp: string | null
    }>,
  ): Promise<void> {
    section.value = { ...section.value, loading: true, error: null }
    try {
      const r = await loader()
      section.value = {
        data: r.data,
        loading: false,
        error: null,
        ts: r.timestamp ? Date.parse(r.timestamp) || Date.now() : Date.now(),
        partial: r.partial,
        degraded: r.degraded,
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
    anyDegraded,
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
