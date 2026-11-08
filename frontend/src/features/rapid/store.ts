// features/rapid/store.ts —— 网盘秒传任务监控状态
// WebSocket 实时推送（主）+ 轮询兜底

import { defineStore } from 'pinia'
import { computed, reactive, ref } from 'vue'
import { AbortError } from '@/api/errors'
import { useWebSocket, type WSEvent } from '@/composables/useWebSocket'
import { useAppStore } from '@/stores/app'
import { useRapidApi } from './api'
import type {
  RapidAttemptView,
  RapidBatchView,
  RapidMediaInfo,
  RapidTaskView,
  StatusFilter,
} from './types'
import {
  isRunningTask,
  isTerminalTask,
  sectionOf,
  sectionQueries,
  tabCountsFrom,
  taskFileName,
  type SectionKey,
  type SectionQuery,
} from './utils'

function isAbort(err: unknown): boolean {
  return err instanceof AbortError
}
function describeError(err: unknown): string {
  if (err instanceof Error) return err.message
  return String(err)
}

function attemptContextChanged(previous: RapidTaskView, fresh: RapidTaskView): boolean {
  return (
    previous.status !== fresh.status ||
    previous.transfer_mode !== fresh.transfer_mode ||
    previous.material_mode !== fresh.material_mode ||
    previous.source_stage !== fresh.source_stage ||
    previous.error_code !== fresh.error_code ||
    previous.error_message !== fresh.error_message ||
    previous.pending_reason !== fresh.pending_reason
  )
}

function updatedMs(t: RapidTaskView): number {
  const ms = Date.parse(String(t.updated_at ?? ''))
  return Number.isFinite(ms) ? ms : 0
}

function createdMs(t: RapidTaskView): number {
  const ms = Date.parse(String(t.created_at ?? ''))
  return Number.isFinite(ms) ? ms : 0
}

// 与后端 _page_order(desc) 同序：created_at 降序，同一时刻按 task_id 降序
function byNewest(a: RapidTaskView, b: RapidTaskView): number {
  return createdMs(b) - createdMs(a) || (a.task_id < b.task_id ? 1 : a.task_id > b.task_id ? -1 : 0)
}

// 同一任务的两份视图：实时推送可能比在途的列表请求新，取更新时间较新的那份
function newer(existing: RapidTaskView, incoming: RapidTaskView): RapidTaskView {
  return updatedMs(existing) > updatedMs(incoming) ? existing : incoming
}

/** 整页重载：以这次取回的为准（按 task_id 去重），之前已有的同一任务若更新，保留之前那份 */
function replaceTasks(previous: RapidTaskView[], incoming: RapidTaskView[]): RapidTaskView[] {
  const prev = new Map(previous.map((t) => [t.task_id, t]))
  const out = new Map<string, RapidTaskView>()
  for (const t of incoming) {
    const seen = out.get(t.task_id) ?? prev.get(t.task_id)
    out.set(t.task_id, seen ? newer(seen, t) : t)
  }
  return [...out.values()]
}

/** 加载更多：追加没见过的任务；已经在列表里的（可能已换区）取较新的那份 */
function appendTasks(current: RapidTaskView[], incoming: RapidTaskView[]): RapidTaskView[] {
  const out = new Map(current.map((t) => [t.task_id, t]))
  for (const t of incoming) {
    const seen = out.get(t.task_id)
    out.set(t.task_id, seen ? newer(seen, t) : t)
  }
  return [...out.values()]
}

// 与后端搜索口径一致：source_path 子串，只忽略 ASCII 大小写（SQLite lower() 只转 ASCII）
function asciiLower(text: string): string {
  return text.replace(/[A-Z]/g, (c) => c.toLowerCase())
}
function matchesQuery(task: RapidTaskView, query: string): boolean {
  return !query || asciiLower(String(task.source_path ?? '')).includes(asciiLower(query))
}

const POLL_INTERVAL_MS = 2000
// 所有秒传任务状态变更都推到这一个频道（与后端 core/websocket/channels.py 的 RAPID_TASKS 对齐）。
const RAPID_TASKS_CHANNEL = 'rapid.tasks'
// 媒体解析单批上限（与后端 RapidMediaResolveRequest 的 max_length=50 对齐）。
const MEDIA_RESOLVE_BATCH = 50

export const useRapidStore = defineStore('rapid', () => {
  const api = useRapidApi()
  const appStore = useAppStore()
  const ws = useWebSocket()

  // —— 列表状态 ——
  // items 是各区已加载任务的并集（按 task_id 去重）；分区由状态派生，任务变状态时自动换区
  const list = reactive({
    items: [] as RapidTaskView[],
    nextCursor: { active: null, attention: null, done: null } as Record<SectionKey, string | null>,
    filter: 'all' as StatusFilter,
    /** 按名字搜索的关键词（已去掉首尾空白）；空串表示不搜索 */
    query: '',
    loading: false,
    error: null as string | null,
    loaded: false,
  })
  const loadingMore = reactive<Record<SectionKey, boolean>>({ active: false, attention: false, done: false })
  // 全量任务按状态计数（后端 status_counts），tab 计数据此汇总，不随当前筛选塌陷
  const statusCounts = ref<Record<string, number>>({})
  const tabCounts = computed(() => tabCountsFrom(statusCounts.value))

  // —— 详情抽屉 ——
  const drawer = reactive({
    open: false,
    taskId: null as string | null,
    task: null as RapidTaskView | null,
    batch: null as RapidBatchView | null,
    attempts: [] as RapidAttemptView[],
    loading: false,
    error: null as string | null,
  })

  let _poll: ReturnType<typeof setInterval> | null = null
  let _listAbort: AbortController | null = null
  let _wsOff: (() => void) | null = null

  // —— 媒体信息装饰（task_id → RapidMediaInfo，纯展示；失败静默保留占位） ——
  const media = ref<Record<string, RapidMediaInfo>>({})
  // 已请求过（含在途/失败）的 task_id：失败不自动重试，避免 TMDB 不可用时反复打后端。
  const _mediaRequested = new Set<string>()

  // —— 批量视图（batch_id → RapidBatchView）：进行中区的批量行按它画分段计数；取不到时按已加载的子任务汇总 ——
  const batchViews = ref<Record<string, RapidBatchView>>({})
  const _batchInflight = new Set<string>()

  async function refreshBatch(batchId: string): Promise<void> {
    if (_batchInflight.has(batchId)) return
    _batchInflight.add(batchId)
    try {
      const view = await api.batches.get(batchId)
      if (view && typeof view === 'object') batchViews.value = { ...batchViews.value, [batchId]: view }
    } catch (err) {
      // 纯展示：取不到就按已加载的子任务汇总
      if (!isAbort(err)) console.warn('rapid batch view load failed:', err)
    } finally {
      _batchInflight.delete(batchId)
    }
  }

  function ensureBatchViews(): Promise<unknown> {
    const ids = new Set(
      list.items.filter((t) => t.batch_id && sectionOf(String(t.status)) === 'active').map((t) => t.batch_id as string),
    )
    return Promise.all([...ids].filter((id) => !batchViews.value[id]).map((id) => refreshBatch(id)))
  }

  async function loadMediaFor(tasks: RapidTaskView[]): Promise<void> {
    const pending = tasks.filter((t) => !_mediaRequested.has(t.task_id))
    if (!pending.length) return
    pending.forEach((t) => _mediaRequested.add(t.task_id))
    for (let i = 0; i < pending.length; i += MEDIA_RESOLVE_BATCH) {
      const batch = pending.slice(i, i + MEDIA_RESOLVE_BATCH)
      try {
        const page = await api.media.resolve(
          batch.map((t) => ({ key: t.task_id, name: taskFileName(t) })),
        )
        media.value = { ...media.value, ...page.items }
      } catch (err) {
        // 装饰失败不打扰用户：卡片继续用占位样式。允许下次 loadTasks 重试。
        batch.forEach((t) => _mediaRequested.delete(t.task_id))
        if (!isAbort(err)) console.warn('rapid media resolve failed:', err)
        return
      }
    }
  }

  // —— 分区：当前筛选下要显示的区，每区的任务（最新在前，与后端 created_at desc 同序）、全量计数、能否加载更多 ——
  const queries = computed<SectionQuery[]>(() => sectionQueries(list.filter))
  const sections = computed(() =>
    queries.value.map((q) => ({
      key: q.key,
      items: list.items.filter((t) => q.statuses.includes(String(t.status))).sort(byNewest),
      total: q.statuses.reduce((n, s) => n + (statusCounts.value[s] ?? 0), 0),
      hasMore: list.nextCursor[q.key] != null,
      loadingMore: loadingMore[q.key],
    })),
  )
  // 当前筛选下可见的全部任务（按区的顺序拼起来）
  const visibleItems = computed(() => sections.value.flatMap((s) => s.items))

  function hasRunning(): boolean {
    return list.items.some((t) => isRunningTask(String(t.status)))
  }

  // ============ 列表加载 ============

  // 每次整页重载递增；加载更多的结果回来时代数变了就丢弃，免得把旧筛选的数据并进来
  let _generation = 0

  async function fetchSection(q: SectionQuery, cursor: string | null, signal?: AbortSignal) {
    // 最新在前：后端默认按创建时间升序，任务多于一页时新任务（含进行中的）会被挤出列表
    const search = list.query ? { q: list.query } : {}
    return api.tasks.list({ limit: q.pageSize, cursor, status: q.statuses.join(','), order: 'desc', ...search }, signal)
  }

  async function loadTasks(): Promise<void> {
    _listAbort?.abort()
    _listAbort = new AbortController()
    const generation = ++_generation
    const plan = queries.value
    list.loading = true
    list.error = null
    try {
      const pages = await Promise.all(plan.map((q) => fetchSection(q, null, _listAbort!.signal)))
      const wanted = new Set(plan.flatMap((q) => q.statuses))
      list.items = replaceTasks(
        list.items,
        pages.flatMap((p) => (p.items ?? []).filter((t) => wanted.has(String(t.status)))),
      )
      for (const key of ['active', 'attention', 'done'] as const) list.nextCursor[key] = null
      plan.forEach((q, i) => (list.nextCursor[q.key] = pages[i].next_cursor ?? null))
      statusCounts.value = pages.at(-1)?.status_counts ?? {}
      list.loaded = true
      appStore.markSynced()
      void loadMediaFor(list.items)
      void ensureBatchViews()
      if (hasRunning()) startRealtime()
      else stopRealtime()
    } catch (err) {
      if (!isAbort(err) && generation === _generation) list.error = describeError(err)
    } finally {
      if (generation === _generation) list.loading = false
    }
  }

  async function loadMore(key: SectionKey): Promise<void> {
    const q = queries.value.find((x) => x.key === key)
    const cursor = list.nextCursor[key]
    if (!q || cursor == null || loadingMore[key]) return
    const generation = _generation
    loadingMore[key] = true
    try {
      const page = await fetchSection(q, cursor)
      if (generation !== _generation) return
      const wanted = new Set(q.statuses)
      const fresh = (page.items ?? []).filter((t) => wanted.has(String(t.status)))
      list.items = appendTasks(list.items, fresh)
      list.nextCursor[key] = page.next_cursor ?? null
      if (page.status_counts) statusCounts.value = page.status_counts
      void loadMediaFor(fresh)
      void ensureBatchViews()
      if (hasRunning()) startRealtime()
    } catch (err) {
      if (!isAbort(err) && generation === _generation) list.error = describeError(err)
    } finally {
      loadingMore[key] = false
    }
  }

  function setFilter(filter: StatusFilter): void {
    if (list.filter === filter) return
    list.filter = filter
    void loadTasks()
  }

  // 按名字搜索：首尾空白去掉；和上次一样就不重新取数
  function setQuery(raw: string): Promise<void> {
    const next = raw.trim()
    if (next === list.query) return Promise.resolve()
    list.query = next
    return loadTasks()
  }

  // ============ 实时推送：WebSocket 主，轮询兜底 ============

  function startRealtime(): void {
    // 订阅 WebSocket 频道（幂等：重复调用不会重复订阅，handler 引用相同）。
    if (_wsOff == null) {
      _wsOff = ws.subscribe(RAPID_TASKS_CHANNEL, _onWsEvent)
    }
    // /ws 握手成功不代表 rapid.tasks 业务事件一定持续送达；
    // 活跃任务始终保留轻量轮询校准，避免进度停在旧快照。
    if (hasRunning()) startPolling()
  }

  function stopRealtime(): void {
    if (_wsOff != null) {
      _wsOff()
      _wsOff = null
    }
    stopPolling()
  }

  function _onWsEvent(evt: WSEvent): void {
    // 后端 payload 形如 {task: RapidTaskView}；type ∈ {task.created, task.updated}。
    const task = (evt.data?.task ?? null) as RapidTaskView | null
    if (task == null) return
    // 新建的任务（TG 机器人等别处提交的）直接插进列表，按状态落到对应区；搜索时不匹配的不插。
    // 列表里没有的 task.updated 不插：可能只是不在已加载的页里，插进来会重复计数
    const isNew = evt.type === 'task.created' && !list.items.some((t) => t.task_id === task.task_id)
    if (isNew && matchesQuery(task, list.query)) insertTask(task)
    else if (!isNew) patchTask(task)
    void loadMediaFor([task])
    if (!hasRunning()) stopRealtime()
  }

  function insertTask(task: RapidTaskView): void {
    list.items = [task, ...list.items]
    bumpStatusCount(String(task.status), 1)
    if (task.batch_id && sectionOf(String(task.status)) === 'active') void refreshBatch(task.batch_id)
  }

  // ============ Fallback 轮询：只刷新运行中的任务 ============

  function startPolling(): void {
    if (_poll != null) return
    _poll = setInterval(() => {
      void pollRunning()
    }, POLL_INTERVAL_MS)
  }

  function stopPolling(): void {
    if (_poll != null) {
      clearInterval(_poll)
      _poll = null
    }
  }

  async function pollRunning(): Promise<void> {
    const running = list.items.filter((t) => isRunningTask(String(t.status)))
    if (!running.length) {
      stopRealtime()
      return
    }
    await Promise.all(
      running.map(async (t) => {
        try {
          const fresh = await api.tasks.get(t.task_id)
          patchTask(fresh)
        } catch (err) {
          if (!isAbort(err)) console.warn('rapid poll failed:', err)
        }
      }),
    )
    if (!hasRunning()) stopRealtime()
  }

  // 本地状态变化（实时推送 / 删除）同步到计数，避免要等下一次整页刷新才更新
  function bumpStatusCount(status: string, delta: number): void {
    const next = (statusCounts.value[status] ?? 0) + delta
    statusCounts.value = { ...statusCounts.value, [status]: Math.max(0, next) }
  }

  function patchTask(fresh: RapidTaskView | undefined): void {
    if (!fresh) return
    const previousDrawerTask = drawer.taskId === fresh.task_id ? drawer.task : null
    const idx = list.items.findIndex((t) => t.task_id === fresh.task_id)
    if (idx >= 0 && list.items[idx].status !== fresh.status) {
      bumpStatusCount(String(list.items[idx].status), -1)
      bumpStatusCount(String(fresh.status), 1)
      // 批量子任务换了状态，批量行的分段计数要跟着变
      if (fresh.batch_id) void refreshBatch(fresh.batch_id)
    }
    if (idx >= 0) list.items[idx] = fresh
    if (drawer.taskId === fresh.task_id) {
      drawer.task = fresh
      if (previousDrawerTask == null || attemptContextChanged(previousDrawerTask, fresh)) {
        void loadAttempts(fresh.task_id)
      }
    }
  }

  // ============ 详情抽屉 ============

  async function openTask(task: RapidTaskView): Promise<void> {
    drawer.open = true
    drawer.taskId = task.task_id
    drawer.task = task
    drawer.batch = null
    drawer.attempts = []
    drawer.error = null
    // 尝试轨迹：拉取该任务的秒传尝试阶段记录（失败不阻塞抽屉）
    void loadAttempts(task.task_id)
    // 批量子任务：附带拉取批量聚合
    if (task.batch_id) {
      drawer.loading = true
      try {
        drawer.batch = await api.batches.get(task.batch_id)
      } catch (err) {
        if (!isAbort(err)) drawer.error = describeError(err)
      } finally {
        drawer.loading = false
      }
    }
  }

  async function loadAttempts(taskId: string): Promise<void> {
    try {
      const attempts = await api.tasks.attempts(taskId)
      if (drawer.taskId === taskId) drawer.attempts = attempts
    } catch (err) {
      if (!isAbort(err)) console.warn('rapid attempts load failed:', err)
    }
  }

  function closeDrawer(): void {
    drawer.open = false
    drawer.taskId = null
    drawer.task = null
    drawer.batch = null
    drawer.attempts = []
    drawer.error = null
  }

  // ============ 操作：重试 / 确认 / 取消 ============

  async function retryTask(taskId: string): Promise<void> {
    await api.tasks.retry(taskId)
    const fresh = await api.tasks.get(taskId)
    patchTask(fresh)
    if (isRunningTask(String(fresh.status)) || fresh.status === 'pending') startRealtime()
  }

  async function confirmTask(taskId: string): Promise<void> {
    await api.tasks.confirm(taskId)
    const fresh = await api.tasks.get(taskId)
    patchTask(fresh)
    if (isRunningTask(String(fresh.status)) || fresh.status === 'pending') startRealtime()
  }

  async function cancelTask(taskId: string): Promise<void> {
    const updated = await api.tasks.cancel(taskId)
    patchTask(updated)
    if (isTerminalTask(String(updated.status)) && !hasRunning()) {
      stopRealtime()
    }
  }

  async function deleteTask(taskId: string): Promise<void> {
    await api.tasks.delete(taskId)
    const removed = list.items.find((task) => task.task_id === taskId)
    if (removed) bumpStatusCount(String(removed.status), -1)
    list.items = list.items.filter((task) => task.task_id !== taskId)
    const nextMedia = { ...media.value }
    delete nextMedia[taskId]
    media.value = nextMedia
    _mediaRequested.delete(taskId)
    if (drawer.taskId === taskId) closeDrawer()
    if (!hasRunning()) stopRealtime()
  }

  async function retryBatch(batchId: string): Promise<void> {
    const updated = await api.batches.retry(batchId)
    if (drawer.batch && drawer.batch.batch_id === batchId) drawer.batch = updated
    await loadTasks()
  }

  async function cancelBatch(batchId: string): Promise<void> {
    const updated = await api.batches.cancel(batchId)
    if (drawer.batch && drawer.batch.batch_id === batchId) drawer.batch = updated
    await loadTasks()
  }

  // ============ 生命周期 ============

  const offRefresh = appStore.onRefresh(() => {
    void loadTasks()
  })

  function dispose(): void {
    stopRealtime()
    _listAbort?.abort()
    offRefresh()
  }

  return {
    list,
    drawer,
    media,
    sections,
    visibleItems,
    batchViews,
    statusCounts,
    tabCounts,
    loadTasks,
    loadMore,
    loadMediaFor,
    setFilter,
    setQuery,
    openTask,
    closeDrawer,
    retryTask,
    confirmTask,
    cancelTask,
    deleteTask,
    retryBatch,
    cancelBatch,
    startPolling,
    stopPolling,
    dispose,
  }
})
