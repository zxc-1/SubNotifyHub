// features/crawler/store.ts —— admin_crawler 全局状态
// 分区：wall（海报墙 + 过滤 + 分页 + 详情）/ tasks（列表 + 选择 + 搜索 + 状态过滤）/ dash（趋势数据）。

import { defineStore } from 'pinia'
import { computed, reactive, ref } from 'vue'
import { useAppStore } from '@/stores/app'
import { AbortError } from '@/api/errors'
import { useWebSocket, type WSEvent } from '@/composables/useWebSocket'
import { DEFAULT_SEARCH_PROVIDERS, normalizeSearchProviders, type SearchProvider } from './searchProviders'
import {
  useCrawlerApi,
  type CrawlerMeta,
  type CrawlerSettings,
  type DashRange,
  type DashboardData,
  type ExternalMeta,
  type Poster,
  type PosterDetail,
  type SectionStockItem,
  type Task,
} from './api'

// 补全竖封后 cover 代理 URL 不变但内容已换（代理带 immutable 缓存头），浏览器会用旧横图。
// 仅当补全返回竖封（meta.coverUrl）且 cover 是本地代理路径时，追加基于 fetchedAt 的稳定
// cache-bust 参数强制重取；幂等替换已有 query，不给站外原图或空 cover 加参数。
function bustedCover(cover: string | undefined, meta: ExternalMeta | null): string {
  const url = String(cover ?? '')
  if (!meta || !String(meta.coverUrl ?? '').trim()) return url
  if (!url.startsWith('/admin/crawler/api/')) return url
  const base = url.split('?')[0]
  const token = String(meta.fetchedAt ?? '').trim() || String(meta.status ?? 'fresh')
  return `${base}?v=${encodeURIComponent(token)}`
}

interface WallState {
  posters: Poster[]
  filters: {
    source: string
    time: 'all' | '24h' | '7d'
    sort: 'newest' | 'oldest'
    query: string
    emby: 'all' | 'in' | 'out'
    number: 'all' | 'has' | 'missing'
  }
  page: number
  pageSize: number
  loading: boolean
  error: string | null
  detail: PosterDetail | null
  detailOpen: boolean
  detailLoading: boolean
}

interface TasksState {
  items: Task[]
  selected: Set<string>
  search: string
  filterStatus: '' | 'paused' | 'failed' | 'running' | 'healthy'
  editingId: string | null
  page: number
  pageSize: number
  loading: boolean
  error: string | null
}

interface DashState {
  range: DashRange
  view: 'sections' | 'sources'
  data: DashboardData | null
  dbSource: string
  dbStock: SectionStockItem[]
  loading: boolean
  error: string | null
}

function describeError(err: unknown): string {
  if (err instanceof Error) return err.message
  return String(err)
}
function isAbort(err: unknown): boolean {
  return err instanceof AbortError
}

// Crawler 任务状态变更频道（与后端 core/websocket/channels.py 的 CRAWLER_TASKS 对齐）
const CRAWLER_TASKS_CHANNEL = 'crawler.tasks'
const CRAWLER_TASKS_DEGRADED_REFRESH_MS = 5_000

export const useCrawlerStore = defineStore('crawler', () => {
  const api = useCrawlerApi()
  const appStore = useAppStore()
  const ws = useWebSocket()

  const ready = ref(false)
  const meta = ref<CrawlerMeta>({ sources: [], sections_by_source: {} })
  const settings = ref<CrawlerSettings | null>(null)
  // settings 是否已成功加载：未加载/失败回退默认 provider；加载后按存值（含空数组=显式清空）。
  const settingsLoaded = ref(false)

  // 外部搜索 provider：单一来源。未加载 → 默认；已加载 → normalize 后存值（空数组隐藏搜索块）。
  const searchProviders = computed<SearchProvider[]>(() => {
    if (!settingsLoaded.value) return [...DEFAULT_SEARCH_PROVIDERS]
    return normalizeSearchProviders(settings.value?.searchProviders)
  })

  // 把已保存/已加载的 settings 应用到 store，让已打开的详情页立即用新 provider。
  function applySettings(saved: CrawlerSettings | null): void {
    settings.value = saved
    settingsLoaded.value = true
  }

  async function loadSettings(): Promise<void> {
    try {
      applySettings(await api.settings.load())
    } catch (err) {
      // 加载失败保持未加载态，searchProviders 回退默认。
      if (!isAbort(err)) console.warn('loadSettings failed:', err)
    }
  }

  // 字段感知 patch 保存：成功后立即 applySettings(saved)，失败保留旧 settings。
  async function saveSettingsPatch(
    patch: Partial<CrawlerSettings>,
  ): Promise<{ ok: boolean; detail?: string }> {
    try {
      const saved = await api.settings.save(patch as CrawlerSettings)
      applySettings(saved)
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  let _wsOff: (() => void) | null = null
  let _wsDegradedOff: (() => void) | null = null
  let _degradedTaskRefreshTimer: ReturnType<typeof setInterval> | null = null
  let _degradedTaskRefreshRunning = false

  const wall = reactive<WallState>({
    posters: [],
    filters: { source: '', time: 'all', sort: 'newest', query: '', emby: 'all', number: 'all' },
    page: 1,
    pageSize: 25,
    loading: false,
    error: null,
    detail: null,
    detailOpen: false,
    detailLoading: false,
  })

  const tasks = reactive<TasksState>({
    items: [],
    selected: new Set(),
    search: '',
    filterStatus: '',
    editingId: null,
    page: 1,
    pageSize: 25,
    loading: false,
    error: null,
  })

  const dash = reactive<DashState>({
    range: 'month',
    view: 'sections',
    data: null,
    dbSource: 'sehuatang',
    dbStock: [],
    loading: false,
    error: null,
  })

  // ----- wall -----

  const filteredPosters = computed<Poster[]>(() => {
    const q = wall.filters.query.trim().toLowerCase()
    const { source, time, sort, emby, number } = wall.filters
    let list = wall.posters.slice()
    if (q) {
      list = list.filter(
        (p) =>
          (p.title ?? '').toLowerCase().includes(q) ||
          String(p.number ?? '').toLowerCase().includes(q) ||
          String(p.tid ?? '').includes(q),
      )
    }
    if (source) list = list.filter((p) => p.source === source)
    if (emby === 'in') list = list.filter((p) => p.emby === true)
    else if (emby === 'out') list = list.filter((p) => p.emby !== true)
    if (number === 'has') list = list.filter((p) => Boolean(p.number))
    else if (number === 'missing') list = list.filter((p) => !p.number)
    const now = Date.now()
    if (time === '24h') list = list.filter((p) => now - p.ts < 86_400_000)
    else if (time === '7d') list = list.filter((p) => now - p.ts < 7 * 86_400_000)
    if (sort === 'oldest') list.sort((a, b) => a.ts - b.ts)
    else list.sort((a, b) => b.ts - a.ts)
    return list
  })

  const pagedPosters = computed<Poster[]>(() => {
    const start = (wall.page - 1) * wall.pageSize
    return filteredPosters.value.slice(start, start + wall.pageSize)
  })

  const totalPages = computed(() =>
    Math.max(1, Math.ceil(filteredPosters.value.length / Math.max(1, wall.pageSize))),
  )

  let detailOpenRequestSeq = 0

  async function loadPosters(refresh = false): Promise<void> {
    wall.loading = true
    wall.error = null
    try {
      wall.posters = refresh ? await api.posters.refresh() : await api.posters.list()
      ready.value = true
      appStore.markSynced()
    } catch (err) {
      if (!isAbort(err)) wall.error = describeError(err)
    } finally {
      wall.loading = false
    }
  }

  function setWallFilter<K extends keyof WallState['filters']>(
    key: K,
    value: WallState['filters'][K],
  ): void {
    wall.filters[key] = value
    wall.page = 1
  }

  function setWallPage(p: number): void {
    wall.page = Math.max(1, Math.min(totalPages.value, p))
  }

  async function openPosterDetail(id: number | string): Promise<void> {
    const requestSeq = ++detailOpenRequestSeq
    const local = wall.posters.find((x) => String(x.id) === String(id))
    wall.detail = (local as PosterDetail) ?? null
    wall.detailOpen = true
    wall.detailLoading = true
    try {
      const d = await api.posters.detail(id)
      if (requestSeq !== detailOpenRequestSeq || !wall.detailOpen) return
      wall.detail = d
      const idx = wall.posters.findIndex((x) => String(x.id) === String(id))
      if (idx >= 0) wall.posters[idx] = { ...wall.posters[idx], ...d }
      void autoRefreshExternalMetaIfNeeded(id, d)
    } catch (err) {
      if (requestSeq === detailOpenRequestSeq && !isAbort(err)) console.warn('openPosterDetail failed:', err)
    } finally {
      if (requestSeq === detailOpenRequestSeq) wall.detailLoading = false
    }
  }

  function closePosterDetail(): void {
    detailOpenRequestSeq += 1
    wall.detailOpen = false
    wall.detailLoading = false
  }

  const autoExternalMetaRefreshInFlight = new Set<string>()

  function shouldAutoRefreshExternalMeta(detail: PosterDetail | null): boolean {
    const number = String(detail?.number ?? '').trim()
    if (!number) return false
    if (!detail?.externalMeta) return true
    const status = String(detail.externalMeta.status ?? '').trim().toLowerCase()
    return status === 'missing' || status === 'failed' || status === 'stale'
  }

  function failedExternalMetaFromError(err: unknown, previous: ExternalMeta | undefined): ExternalMeta {
    return {
      ...previous,
      status: 'failed',
      errorMessage: describeError(err),
    }
  }

  function isSameDetail(id: number | string): boolean {
    return !!wall.detail && String(wall.detail.id) === String(id)
  }

  function isCurrentOpenDetail(id: number | string): boolean {
    return wall.detailOpen && isSameDetail(id)
  }

  function restoreIgnoredRefreshState(id: number | string, previous: ExternalMeta | undefined): void {
    if (!isSameDetail(id)) return
    if (String(wall.detail?.externalMeta?.status ?? '') !== 'refreshing') return
    wall.detail = {
      ...wall.detail!,
      externalMeta: previous ?? { status: 'missing' },
    }
  }

  async function deliverPoster(
    id: number | string,
  ): Promise<{ ok: boolean; queued?: boolean; deliverTo?: string; detail?: string }> {
    try {
      const res = await api.posters.deliver(id)
      const p = wall.posters.find((x) => String(x.id) === String(id))
      if (p && res.queued) p.status = 'queued'
      return { ok: true, queued: !!res.queued, deliverTo: res.deliver_to }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  // 刷新/补全第三方资料：写回详情 externalMeta 与列表项 externalMetaStatus。
  // provider 失败属“刷新结果”（envelope success:true），旧资料仍保留，此处不抛错。
  async function refreshPosterExternalMeta(
    id: number | string,
    options: { force?: boolean; automatic?: boolean } = {},
  ): Promise<{ ok: boolean; detail?: string }> {
    const sameOpenDetail = isCurrentOpenDetail(id)
    const previousExternalMeta = sameOpenDetail ? wall.detail?.externalMeta : undefined
    if (sameOpenDetail) {
      wall.detail = {
        ...wall.detail!,
        // refreshing 态：保留已有字段。ExternalMetaStatus 含 string 且其余字段可选，故无需强断；
        // 首次补全时 externalMeta 原为 undefined，展开得合法 { status } 对象。
        externalMeta: {
          ...previousExternalMeta,
          status: 'refreshing' as const,
          refreshSource: options.automatic ? 'auto' : 'manual',
        },
      }
    }
    try {
      const res = await api.posters.refreshExternalMeta(id, { force: options.force ?? true })
      const meta = res?.externalMeta ?? null
      if (meta && isCurrentOpenDetail(id)) {
        wall.detail = { ...wall.detail!, externalMeta: meta, cover: bustedCover(wall.detail!.cover, meta) }
      } else {
        restoreIgnoredRefreshState(id, previousExternalMeta)
      }
      const idx = wall.posters.findIndex((x) => String(x.id) === String(id))
      if (idx >= 0 && meta?.status) {
        wall.posters[idx] = { ...wall.posters[idx], externalMetaStatus: meta.status }
      }
      return { ok: true }
    } catch (err) {
      if (isCurrentOpenDetail(id)) {
        wall.detail = {
          ...wall.detail!,
          externalMeta: previousExternalMeta ?? failedExternalMetaFromError(err, wall.detail!.externalMeta),
        }
      } else {
        restoreIgnoredRefreshState(id, previousExternalMeta)
      }
      return { ok: false, detail: describeError(err) }
    }
  }

  async function autoRefreshExternalMetaIfNeeded(id: number | string, detail: PosterDetail): Promise<void> {
    const key = String(id)
    if (!shouldAutoRefreshExternalMeta(detail)) return
    if (autoExternalMetaRefreshInFlight.has(key)) return
    autoExternalMetaRefreshInFlight.add(key)
    try {
      await refreshPosterExternalMeta(id, { force: false, automatic: true })
    } finally {
      autoExternalMetaRefreshInFlight.delete(key)
    }
  }

  // ----- tasks -----

  const filteredTasks = computed<Task[]>(() => {
    const q = tasks.search.trim().toLowerCase()
    let list = tasks.items.slice()
    if (tasks.filterStatus) {
      const fs = tasks.filterStatus
      list = list.filter((t) => {
        const s = String(t.healthStatus || t.runStatus || '').toLowerCase()
        if (fs === 'paused') return !t.enabled
        if (fs === 'failed') return t.enabled && s === 'failed'
        if (fs === 'running') return t.enabled && s === 'running'
        if (fs === 'healthy') return t.enabled && ['success', 'ready'].includes(s)
        return true
      })
    }
    if (q) {
      list = list.filter((t) => {
        const hay = [t.name, ...(t.sources ?? []), ...(t.sections ?? []), ...(t.keywords ?? [])]
          .join(' ')
          .toLowerCase()
        return hay.includes(q)
      })
    }
    return list
  })

  // ----- tasks 分页（与海报墙同模式：store 切片，UI 翻页） -----
  const tasksTotalPages = computed(() =>
    Math.max(1, Math.ceil(filteredTasks.value.length / Math.max(1, tasks.pageSize))),
  )

  const pagedTasks = computed<Task[]>(() => {
    const start = (tasks.page - 1) * tasks.pageSize
    return filteredTasks.value.slice(start, start + tasks.pageSize)
  })

  function setTasksPage(p: number): void {
    tasks.page = Math.max(1, Math.min(tasksTotalPages.value, p))
  }

  // 搜索变化回到第一页，避免停在空页（过滤后总数变小）
  function setTasksSearch(q: string): void {
    tasks.search = q
    tasks.page = 1
  }

  async function loadTasks(): Promise<void> {
    tasks.loading = true
    tasks.error = null
    try {
      tasks.items = await api.tasks.list()
      startRealtimeTaskUpdates()
    } catch (err) {
      if (!isAbort(err)) tasks.error = describeError(err)
    } finally {
      tasks.loading = false
    }
  }

  // ============ 实时推送：WebSocket 订阅任务状态变更 ============

  function startRealtimeTaskUpdates(): void {
    // 订阅 WebSocket 频道（幂等：重复调用不会重复订阅）
    if (_wsOff == null) {
      _wsOff = ws.subscribe(CRAWLER_TASKS_CHANNEL, _onTaskWsEvent)
    }
    if (_wsDegradedOff == null) {
      _wsDegradedOff = ws.onDegradedChange((degraded) => {
        if (degraded) startDegradedTaskRefresh(true)
        else stopDegradedTaskRefresh()
      })
    }
    if (ws.state.degraded) startDegradedTaskRefresh()
  }

  function stopRealtimeTaskUpdates(): void {
    if (_wsOff != null) {
      _wsOff()
      _wsOff = null
    }
    if (_wsDegradedOff != null) {
      _wsDegradedOff()
      _wsDegradedOff = null
    }
    stopDegradedTaskRefresh()
  }

  async function refreshTasksForDegradedWs(): Promise<void> {
    if (_degradedTaskRefreshRunning) return
    _degradedTaskRefreshRunning = true
    try {
      await loadTasks()
    } finally {
      _degradedTaskRefreshRunning = false
    }
  }

  function startDegradedTaskRefresh(immediate = false): void {
    if (immediate) void refreshTasksForDegradedWs()
    if (_degradedTaskRefreshTimer != null) return
    _degradedTaskRefreshTimer = setInterval(() => {
      void refreshTasksForDegradedWs()
    }, CRAWLER_TASKS_DEGRADED_REFRESH_MS)
  }

  function stopDegradedTaskRefresh(): void {
    if (_degradedTaskRefreshTimer != null) {
      clearInterval(_degradedTaskRefreshTimer)
      _degradedTaskRefreshTimer = null
    }
  }

  function _onTaskWsEvent(evt: WSEvent): void {
    // 后端 payload 形如 {task: Task}；type = 'task.updated'
    const task = (evt.data?.task ?? null) as Task | null
    if (task == null) return
    patchTask(task)
  }

  function patchTask(fresh: Task): void {
    const idx = tasks.items.findIndex((t) => t.id === fresh.id)
    if (idx >= 0) {
      // 合并更新：保留本地字段，只更新后端推送的字段
      tasks.items[idx] = { ...tasks.items[idx], ...fresh }
    } else {
      // 新任务：追加到列表
      tasks.items = [...tasks.items, fresh]
    }
  }

  async function loadMeta(): Promise<void> {
    try {
      meta.value = await api.meta()
    } catch (err) {
      if (!isAbort(err)) console.warn('loadMeta failed:', err)
    }
  }

  async function toggleTask(
    id: string,
    enabled: boolean,
  ): Promise<{ ok: boolean; detail?: string }> {
    try {
      await api.tasks.toggle(id, enabled)
      const t = tasks.items.find((x) => x.id === id)
      if (t) t.enabled = enabled
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  async function runTask(id: string): Promise<{ ok: boolean; got?: number; detail?: string }> {
    try {
      const r = await api.tasks.run(id)
      if (r.task) {
        const idx = tasks.items.findIndex((x) => x.id === id)
        if (idx >= 0) tasks.items[idx] = { ...tasks.items[idx], ...r.task }
      }
      return { ok: true, got: r.got }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  async function deleteTask(id: string): Promise<{ ok: boolean; detail?: string }> {
    try {
      await api.tasks.remove(id)
      tasks.items = tasks.items.filter((x) => x.id !== id)
      tasks.selected.delete(id)
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  async function upsertTask(payload: Task): Promise<{ ok: boolean; detail?: string }> {
    try {
      const saved = await api.tasks.upsert(payload)
      const idx = tasks.items.findIndex((x) => x.id === saved.id)
      if (idx >= 0) tasks.items[idx] = saved
      else tasks.items = [...tasks.items, saved]
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  function toggleTaskSelect(id: string): void {
    if (tasks.selected.has(id)) tasks.selected.delete(id)
    else tasks.selected.add(id)
    tasks.selected = new Set(tasks.selected)
  }

  function clearTaskSelect(): void {
    tasks.selected = new Set()
  }

  function selectAllVisible(): void {
    const ids = new Set(filteredTasks.value.map((t) => t.id))
    tasks.selected = ids
  }

  // ----- dash -----

  async function loadDashboard(): Promise<void> {
    dash.loading = true
    dash.error = null
    try {
      dash.data = await api.dash.get(dash.range)
    } catch (err) {
      if (!isAbort(err)) dash.error = describeError(err)
    } finally {
      dash.loading = false
    }
  }

  async function loadDbStock(): Promise<void> {
    try {
      dash.dbStock = await api.stats.sectionStock(dash.dbSource)
    } catch (err) {
      if (!isAbort(err)) console.warn('loadDbStock failed:', err)
    }
  }

  function setDashRange(range: DashRange): void {
    dash.range = range
    void loadDashboard()
  }

  function setDashView(view: DashState['view']): void {
    dash.view = view
  }

  function setDbSource(source: string): void {
    dash.dbSource = source
    void loadDbStock()
  }

  // ----- composite -----

  async function refreshAll(): Promise<void> {
    await Promise.allSettled([
      loadPosters(),
      loadTasks(),
      loadMeta(),
      loadDashboard(),
      loadDbStock(),
    ])
  }

  const offRefresh = appStore.onRefresh(() => {
    void refreshAll()
  })

  function dispose(): void {
    stopRealtimeTaskUpdates()
    offRefresh()
  }

  return {
    ready,
    meta,
    settings,
    searchProviders,
    loadSettings,
    saveSettingsPatch,
    applySettings,
    wall,
    tasks,
    dash,
    filteredPosters,
    pagedPosters,
    totalPages,
    filteredTasks,
    pagedTasks,
    tasksTotalPages,
    setTasksPage,
    setTasksSearch,
    // wall
    loadPosters,
    setWallFilter,
    setWallPage,
    openPosterDetail,
    closePosterDetail,
    deliverPoster,
    refreshPosterExternalMeta,
    // tasks
    loadTasks,
    loadMeta,
    toggleTask,
    runTask,
    deleteTask,
    upsertTask,
    toggleTaskSelect,
    clearTaskSelect,
    selectAllVisible,
    // dash
    loadDashboard,
    loadDbStock,
    setDashRange,
    setDashView,
    setDbSource,
    // composite
    refreshAll,
    dispose,
    api,
  }
})
