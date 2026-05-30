// features/rapid/store.ts —— 网盘秒传任务监控状态
// SSE 实时推送 + fallback 轮询模式

import { defineStore } from 'pinia'
import { reactive, ref } from 'vue'
import { AbortError } from '@/api/errors'
import { useAppStore } from '@/stores/app'
import { useRapidApi } from './api'
import type { RapidBatchView, RapidTaskView, StatusFilter } from './types'
import { filterToQuery, isRunningTask, isTerminalTask, matchesFilter } from './utils'

function isAbort(err: unknown): boolean {
  return err instanceof AbortError
}
function describeError(err: unknown): string {
  if (err instanceof Error) return err.message
  return String(err)
}

const POLL_INTERVAL_MS = 2000
const DEFAULT_LIMIT = 50
const SSE_MAX_RETRIES = 3
const SSE_RECONNECT_BASE_MS = 1000
const SSE_RECONNECT_MAX_MS = 30000

export const useRapidStore = defineStore('rapid', () => {
  const api = useRapidApi()
  const appStore = useAppStore()

  // —— 列表状态 ——
  const list = reactive({
    items: [] as RapidTaskView[],
    nextCursor: null as string | null,
    filter: 'all' as StatusFilter,
    loading: false,
    error: null as string | null,
    loaded: false,
  })

  // —— 详情抽屉 ——
  const drawer = reactive({
    open: false,
    taskId: null as string | null,
    task: null as RapidTaskView | null,
    batch: null as RapidBatchView | null,
    loading: false,
    error: null as string | null,
  })

  let _poll: ReturnType<typeof setInterval> | null = null
  let _listAbort: AbortController | null = null
  let _sse: EventSource | null = null
  let _sseRetries = 0
  let _sseReconnectTimer: ReturnType<typeof setTimeout> | null = null
  let _useFallbackPolling = false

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
      const page = await api.tasks.list(
        { limit: DEFAULT_LIMIT, status: filterToQuery(list.filter) },
        _listAbort.signal,
      )
      list.items = page.items ?? []
      list.nextCursor = page.next_cursor ?? null
      list.loaded = true
      recomputeVisible()
      appStore.markSynced()
      if (hasRunning()) startSSE()
      else {
        stopSSE()
        stopPolling()
      }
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

  // ============ SSE 实时推送 ============

  function startSSE(): void {
    stopSSE()
    if (_useFallbackPolling) {
      startPolling()
      return
    }

    try {
      _sse = new EventSource('/api/netdisk-rapid/tasks/stream')

      _sse.addEventListener('task_update', (e: MessageEvent) => {
        try {
          const running = JSON.parse(e.data) as RapidTaskView[]
          running.forEach((fresh) => patchTask(fresh))
          recomputeVisible()
          _sseRetries = 0 // 成功接收，重置重试计数
        } catch (err) {
          console.warn('rapid SSE parse failed:', err)
        }
      })

      _sse.addEventListener('heartbeat', () => {
        _sseRetries = 0
      })

      _sse.onerror = () => {
        stopSSE()
        _sseRetries++
        if (_sseRetries >= SSE_MAX_RETRIES) {
          console.warn('rapid SSE failed 3 times, fallback to polling')
          _useFallbackPolling = true
          startPolling()
        } else {
          // 指数退避重连
          const delay = Math.min(SSE_RECONNECT_BASE_MS * 2 ** (_sseRetries - 1), SSE_RECONNECT_MAX_MS)
          _sseReconnectTimer = setTimeout(() => {
            if (hasRunning()) startSSE()
          }, delay)
        }
      }
    } catch (err) {
      console.warn('rapid SSE init failed:', err)
      _useFallbackPolling = true
      startPolling()
    }
  }

  function stopSSE(): void {
    if (_sse != null) {
      _sse.close()
      _sse = null
    }
    if (_sseReconnectTimer != null) {
      clearTimeout(_sseReconnectTimer)
      _sseReconnectTimer = null
    }
  }

  // ============ Fallback 轮询：只刷新运行中的任务 ============

  function startPolling(): void {
    stopPolling()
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
      stopPolling()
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
    if (!hasRunning()) stopPolling()
  }

  function patchTask(fresh: RapidTaskView | undefined): void {
    if (!fresh) return
    const idx = list.items.findIndex((t) => t.task_id === fresh.task_id)
    if (idx >= 0) list.items[idx] = fresh
    if (drawer.taskId === fresh.task_id) drawer.task = fresh
  }

  // ============ 详情抽屉 ============

  async function openTask(task: RapidTaskView): Promise<void> {
    drawer.open = true
    drawer.taskId = task.task_id
    drawer.task = task
    drawer.batch = null
    drawer.error = null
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

  function closeDrawer(): void {
    drawer.open = false
    drawer.taskId = null
    drawer.task = null
    drawer.batch = null
    drawer.error = null
  }

  // ============ 操作：重试 / 取消 ============

  async function retryTask(taskId: string): Promise<void> {
    await api.tasks.retry(taskId)
    const fresh = await api.tasks.get(taskId)
    patchTask(fresh)
    recomputeVisible()
    if (isRunningTask(String(fresh.status)) || fresh.status === 'pending') startSSE()
  }

  async function cancelTask(taskId: string): Promise<void> {
    const updated = await api.tasks.cancel(taskId)
    patchTask(updated)
    recomputeVisible()
    if (isTerminalTask(String(updated.status)) && !hasRunning()) {
      stopSSE()
      stopPolling()
    }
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
    stopSSE()
    stopPolling()
    _listAbort?.abort()
    offRefresh()
  }

  return {
    list,
    drawer,
    visibleItems,
    loadTasks,
    setFilter,
    openTask,
    closeDrawer,
    retryTask,
    cancelTask,
    retryBatch,
    cancelBatch,
    startPolling,
    stopPolling,
    dispose,
  }
})
