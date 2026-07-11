// features/crawler/store.ts —— admin_crawler 全局状态
// 分区：wall（海报墙 + 过滤 + 分页 + 详情）/ tasks（列表 + 选择 + 搜索 + 状态过滤）/ dash（趋势数据）。

import { defineStore } from 'pinia'
import { computed, reactive, ref } from 'vue'
import { useAppStore } from '@/stores/app'
import { AbortError, ApiError } from '@/api/errors'
import { useWebSocket, type WSEvent } from '@/composables/useWebSocket'
import { DEFAULT_SEARCH_PROVIDERS, normalizeSearchProviders, type SearchProvider } from './searchProviders'
import {
  useCrawlerApi,
  type CrawlerMeta,
  type CrawlerSettings,
  type DashRange,
  type DashboardData,
  type ExternalMeta,
  type ImportJob,
  type ImportPreview,
  type ImportPreviewOptions,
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

// 导入向导状态机（与旧 CrawlerImportModal 完全一致的状态集）。
type ImportStatus =
  | 'idle'
  | 'previewing'
  | 'previewReady'
  | 'previewBlocked'
  | 'previewError'
  | 'submitting'
  | 'polling'
  | 'done'
  | 'applyError'

type ImportPollMode = 'preview' | 'apply'

interface ImportStoreState {
  status: ImportStatus
  preview: ImportPreview | null
  job: ImportJob | null
  errorMessage: string
  uploadLoaded: number
  uploadTotal: number | null
  applyRetryable: boolean
  pollRetrying: boolean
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

  // ----- import（数据导入向导：状态机 + 后台 job 轮询，单一真源）-----
  // 从 CrawlerImportModal 上移到 store：状态、轮询定时器、preview/apply 双模式、传输抖动重试
  // 全部常驻 store，切页/关 modal 不丢；ImportDock（全局 Teleport）与 modal 共读同一状态。
  // 状态机与旧 modal 完全一致：idle → previewing → previewReady/previewBlocked/previewError
  //   → submitting → polling → done/applyError。

  const IMPORT_POLL_INTERVAL_MS = 1500
  const IMPORT_MAX_POLL_TRANSFER_FAILURES = 5

  const importState = reactive<ImportStoreState>({
    status: 'idle',
    preview: null,
    job: null,
    errorMessage: '',
    uploadLoaded: 0,
    uploadTotal: null,
    applyRetryable: false,
    pollRetrying: false,
  })

  let _importPollTimer: ReturnType<typeof setInterval> | null = null
  let _importPreviewAbort: AbortController | null = null
  let _importPollFailures = 0

  // busy：submitting/apply 轮询期；preview 轮询期（job 已建、后台跑分类）也算 busy，避免离开丢 job。
  // preview 上传阶段（job 未建）仍可取消关闭，不算 busy。
  const importBusy = computed(
    () =>
      importState.status === 'submitting' ||
      importState.status === 'polling' ||
      (importState.status === 'previewing' && importState.job !== null),
  )

  // 上传进度百分比：总大小未知时 null（不确定态）。
  const importUploadPct = computed<number | null>(() => {
    if (!importState.uploadTotal || importState.uploadTotal <= 0) return null
    return Math.min(100, Math.round((importState.uploadLoaded / importState.uploadTotal) * 100))
  })

  // job 行进度百分比：total_rows 未知时 null（进度条走不确定动画）。
  const importJobPct = computed<number | null>(() => {
    const j = importState.job
    if (!j || !j.total_rows || j.total_rows <= 0) return null
    return Math.min(100, Math.round((j.progress_rows / j.total_rows) * 100))
  })

  // dock 显隐：进行中（previewing/submitting/polling）即展示，与 dedup ProgressDock 一致。
  const importActive = computed(
    () =>
      importState.status === 'previewing' ||
      importState.status === 'submitting' ||
      importState.status === 'polling',
  )

  function _stopImportPolling(): void {
    if (_importPollTimer) {
      clearInterval(_importPollTimer)
      _importPollTimer = null
    }
  }

  function _abortImportPreview(): void {
    if (_importPreviewAbort) {
      _importPreviewAbort.abort()
      _importPreviewAbort = null
    }
  }

  function resetImportForNewFile(): void {
    _abortImportPreview()
    _stopImportPolling()
    importState.preview = null
    importState.job = null
    importState.errorMessage = ''
    _importPollFailures = 0
    importState.uploadLoaded = 0
    importState.uploadTotal = null
    importState.applyRetryable = false
    importState.pollRetrying = false
  }

  function resetImportToIdle(): void {
    resetImportForNewFile()
    importState.status = 'idle'
  }

  async function startImportPreview(file: File): Promise<void> {
    resetImportForNewFile()
    importState.status = 'previewing'
    const controller = new AbortController()
    _importPreviewAbort = controller
    try {
      const queued = await api.imports.preview(file, {
        signal: controller.signal,
        onProgress: (loaded: number, total: number | null) => {
          importState.uploadLoaded = loaded
          importState.uploadTotal = total
        },
      } as ImportPreviewOptions)
      _importPreviewAbort = null
      importState.job = queued
      _importPollFailures = 0
      importState.pollRetrying = false
      _startImportPolling(queued.job_id, 'preview')
    } catch (err) {
      _importPreviewAbort = null
      if (err instanceof AbortError) return // 用户取消，静默
      importState.errorMessage = err instanceof Error ? err.message : '预检失败'
      importState.status = 'previewError'
    }
  }

  // 提交 apply 并进入轮询。onConfirm 与 retry 共用；不经 canConfirm 门禁，
  // 以便可恢复 applyError 复用同一 import_id 重新提交。
  async function submitImportApply(): Promise<void> {
    if (!importState.preview) return
    importState.status = 'submitting'
    importState.pollRetrying = false
    try {
      const queued = await api.imports.apply({ import_id: importState.preview.import_id, confirm: true })
      importState.job = queued
      importState.status = 'polling'
      _importPollFailures = 0
      _startImportPolling(queued.job_id, 'apply')
    } catch (err) {
      importState.errorMessage = err instanceof Error ? err.message : '提交失败'
      // 建 job 失败按业务错误分层：会话/认证/4xx 合同错误不可复用原 import_id。
      if (err instanceof ApiError) {
        importState.applyRetryable =
          err.status >= 500 && err.code !== 'IMPORT_PREVIEW_EXPIRED' && err.code !== 'IMPORT_JOB_NOT_FOUND'
      } else {
        // 网络/超时可恢复：允许复用 import_id 重试。
        importState.applyRetryable = true
      }
      importState.status = 'applyError'
    }
  }

  function retryImport(): void {
    void submitImportApply()
  }

  function _startImportPolling(jobId: string, mode: ImportPollMode): void {
    _stopImportPolling()
    _importPollTimer = setInterval(() => void _importPollOnce(jobId, mode), IMPORT_POLL_INTERVAL_MS)
    void _importPollOnce(jobId, mode)
  }

  async function _importPollOnce(jobId: string, mode: ImportPollMode): Promise<void> {
    try {
      const j = await api.imports.jobStatus(jobId)
      _importPollFailures = 0
      importState.pollRetrying = false
      importState.job = j
      if (j.status === 'succeeded') {
        _stopImportPolling()
        if (mode === 'preview') _onImportPreviewSucceeded(j)
        else importState.status = 'done'
      } else if (j.status === 'failed') {
        _stopImportPolling()
        if (mode === 'preview') {
          importState.errorMessage = j.error?.message ?? '预检失败'
          importState.status = 'previewError'
        } else {
          importState.errorMessage = j.error?.message ?? '导入失败'
          importState.applyRetryable = true
          importState.status = 'applyError'
        }
      }
    } catch (err) {
      if (mode === 'preview') {
        _onImportPreviewPollError(err)
        return
      }
      _onImportApplyPollError(err)
    }
  }

  function _onImportPreviewSucceeded(j: ImportJob): void {
    const p = j.preview ?? null
    if (p === null) {
      importState.errorMessage = '预检结果缺失，请重新上传'
      importState.status = 'previewError'
      return
    }
    importState.preview = p
    importState.status = p.errors && p.errors.length > 0 ? 'previewBlocked' : 'previewReady'
  }

  // apply 轮询错误分层：会话丢失/401/业务 4xx 立即定型；传输抖动累计到阈值才 applyError。
  function _onImportApplyPollError(err: unknown): void {
    if (err instanceof ApiError) {
      if (err.code === 'IMPORT_JOB_NOT_FOUND' || err.code === 'IMPORT_PREVIEW_EXPIRED') {
        _stopImportPolling()
        importState.errorMessage = '导入会话已丢失，请重新上传预检'
        importState.applyRetryable = false
        importState.status = 'applyError'
        return
      }
      if (err.status === 401) {
        _stopImportPolling()
        importState.applyRetryable = false
        importState.status = 'applyError'
        return
      }
      if (err.status < 500) {
        _stopImportPolling()
        importState.errorMessage = err.message
        importState.applyRetryable = false
        importState.status = 'applyError'
        return
      }
    }
    _importPollFailures += 1
    if (_importPollFailures >= IMPORT_MAX_POLL_TRANSFER_FAILURES) {
      _stopImportPolling()
      importState.errorMessage = '轮询多次失败，请重试导入'
      importState.applyRetryable = true
      importState.status = 'applyError'
    } else {
      importState.pollRetrying = true
    }
  }

  // preview 只读、无写副作用：任何不可恢复错误都回 previewError 重选文件；仅传输抖动保持轮询重试。
  function _onImportPreviewPollError(err: unknown): void {
    if (err instanceof ApiError) {
      if (err.code === 'IMPORT_JOB_NOT_FOUND' || err.code === 'IMPORT_PREVIEW_EXPIRED' || err.status === 401 || err.status < 500) {
        _stopImportPolling()
        importState.errorMessage = err.status === 401 ? '' : err.message || '预检失败'
        importState.status = 'previewError'
        return
      }
    }
    _importPollFailures += 1
    if (_importPollFailures >= IMPORT_MAX_POLL_TRANSFER_FAILURES) {
      _stopImportPolling()
      importState.errorMessage = '预检轮询多次失败，请重试'
      importState.status = 'previewError'
    } else {
      importState.pollRetrying = true
    }
  }

  // 上传中关闭 modal：abort 上传请求（job 未建时）。job 已建则交给 dock 继续。
  function onImportModalClosed(): void {
    if (importState.status === 'previewing' && importState.job === null) {
      _abortImportPreview()
      importState.status = 'idle'
    }
  }

  // 切页返回/刷新后 rehydrate：拉活跃 job，非终态则重建轮询接上进度。
  async function refreshActiveImport(): Promise<void> {
    if (importBusy.value || _importPollTimer !== null) return
    try {
      const r = await api.imports.active()
      if (!r.active || !r.job) return
      const job = r.job
      importState.job = job
      const mode: ImportPollMode = job.kind === 'preview' ? 'preview' : 'apply'
      importState.status = mode === 'preview' ? 'previewing' : 'polling'
      _importPollFailures = 0
      _startImportPolling(job.job_id, mode)
    } catch (err) {
      if (!isAbort(err)) console.warn('refreshActiveImport failed:', err)
    }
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
    // 注意：不在此停 import 轮询——ImportDock 是全局挂载（App.vue），导入进度须跨页面存活；
    // 离开 WallPage 不应冻结导入。轮询在 job 进终态时自然停止。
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
    // import
    importState,
    importBusy,
    importActive,
    importUploadPct,
    importJobPct,
    startImportPreview,
    submitImportApply,
    retryImport,
    resetImportForNewFile,
    resetImportToIdle,
    onImportModalClosed,
    refreshActiveImport,
    // composite
    refreshAll,
    dispose,
    api,
  }
})
