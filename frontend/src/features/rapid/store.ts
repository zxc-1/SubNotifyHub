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
  filterToQuery,
  isRunningTask,
  isTerminalTask,
  matchesFilter,
  tabCountsFrom,
  taskFileName,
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

const POLL_INTERVAL_MS = 2000
const DEFAULT_LIMIT = 50
// 所有秒传任务状态变更都推到这一个频道（与后端 core/websocket/channels.py 的 RAPID_TASKS 对齐）。
const RAPID_TASKS_CHANNEL = 'rapid.tasks'
// 媒体解析单批上限（与后端 RapidMediaResolveRequest 的 max_length=50 对齐）。
const MEDIA_RESOLVE_BATCH = 50

export const useRapidStore = defineStore('rapid', () => {
  const api = useRapidApi()
  const appStore = useAppStore()
  const ws = useWebSocket()

  // —— 列表状态 ——
  const list = reactive({
    items: [] as RapidTaskView[],
    nextCursor: null as string | null,
    filter: 'all' as StatusFilter,
    loading: false,
    error: null as string | null,
    loaded: false,
  })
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

  // 按筛选展示的列表（running/all 走前端过滤）
  const visibleItems = ref<RapidTaskView[]>([])
  function recomputeVisible(): void {
    visibleItems.value = list.items.filter((t) => matchesFilter(String(t.status), list.filter))
  }

  function hasRunning(): boolean {
    return list.items.some((t) => isRunningTask(String(t.status)))
  }

  // ============ 列表加载 ============

  async function loadTasks(): Promise<void> {
    _listAbort?.abort()
    _listAbort = new AbortController()
    list.loading = true
    list.error = null
    try {
      // 最新在前：后端默认按创建时间升序，任务多于一页时新任务（含进行中的）会被挤出列表
      const page = await api.tasks.list(
        { limit: DEFAULT_LIMIT, status: filterToQuery(list.filter), order: 'desc' },
        _listAbort.signal,
      )
      list.items = page.items ?? []
      list.nextCursor = page.next_cursor ?? null
      statusCounts.value = page.status_counts ?? {}
      list.loaded = true
      recomputeVisible()
      appStore.markSynced()
      void loadMediaFor(list.items)
      if (hasRunning()) startRealtime()
      else stopRealtime()
    } catch (err) {
      if (!isAbort(err)) list.error = describeError(err)
    } finally {
      list.loading = false
    }
  }

  function setFilter(filter: StatusFilter): void {
    if (list.filter === filter) return
    list.filter = filter
    void loadTasks()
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
    patchTask(task)
    recomputeVisible()
    void loadMediaFor([task])
    if (!hasRunning()) stopRealtime()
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
    recomputeVisible()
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
    recomputeVisible()
    if (isRunningTask(String(fresh.status)) || fresh.status === 'pending') startRealtime()
  }

  async function confirmTask(taskId: string): Promise<void> {
    await api.tasks.confirm(taskId)
    const fresh = await api.tasks.get(taskId)
    patchTask(fresh)
    recomputeVisible()
    if (isRunningTask(String(fresh.status)) || fresh.status === 'pending') startRealtime()
  }

  async function cancelTask(taskId: string): Promise<void> {
    const updated = await api.tasks.cancel(taskId)
    patchTask(updated)
    recomputeVisible()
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
    recomputeVisible()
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
    visibleItems,
    statusCounts,
    tabCounts,
    loadTasks,
    loadMediaFor,
    setFilter,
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
