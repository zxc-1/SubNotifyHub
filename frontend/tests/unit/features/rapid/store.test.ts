// 网盘秒传 store 单元测试
// Mock 策略：vi.mock useRapidApi / useAppStore / EventSource，隔离 API 与全局状态

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { AbortError } from '@/api/errors'
import type { RapidApi } from '@/features/rapid/api'
import type { RapidBatchView, RapidTaskPage, RapidTaskView, RapidSubmitReceipt } from '@/features/rapid/types'

// ============ Mock EventSource ============

class MockEventSource {
  url: string
  readyState: number = 0
  onopen: ((event: Event) => void) | null = null
  onmessage: ((event: MessageEvent) => void) | null = null
  onerror: ((event: Event) => void) | null = null
  private listeners: Map<string, Set<(event: MessageEvent) => void>> = new Map()

  constructor(url: string) {
    this.url = url
    this.readyState = 1 // OPEN
  }

  addEventListener(type: string, listener: (event: MessageEvent) => void): void {
    if (!this.listeners.has(type)) {
      this.listeners.set(type, new Set())
    }
    this.listeners.get(type)!.add(listener)
  }

  removeEventListener(type: string, listener: (event: MessageEvent) => void): void {
    this.listeners.get(type)?.delete(listener)
  }

  close(): void {
    this.readyState = 2 // CLOSED
  }

  // 测试辅助：模拟接收事件
  _emit(type: string, data: string): void {
    const event = new MessageEvent(type, { data })
    this.listeners.get(type)?.forEach((listener) => listener(event))
  }

  // 测试辅助：模拟错误
  _emitError(): void {
    if (this.onerror) {
      this.onerror(new Event('error'))
    }
  }
}

let mockEventSourceInstance: MockEventSource | null = null

global.EventSource = vi.fn((url: string) => {
  mockEventSourceInstance = new MockEventSource(url)
  return mockEventSourceInstance
}) as unknown as typeof EventSource

// ============ Mock 工厂 ============

const mockMarkSynced = vi.fn()
const mockOnRefresh = vi.fn<(fn: () => void) => () => void>(() => vi.fn())

vi.mock('@/stores/app', () => ({
  useAppStore: () => ({
    markSynced: mockMarkSynced,
    onRefresh: mockOnRefresh,
  }),
}))

// 构造可控的 mock API
function createMockApi(): {
  api: RapidApi
  mocks: {
    tasksList: ReturnType<typeof vi.fn>
    tasksGet: ReturnType<typeof vi.fn>
    tasksRetry: ReturnType<typeof vi.fn>
    tasksCancel: ReturnType<typeof vi.fn>
    batchesGet: ReturnType<typeof vi.fn>
    batchesRetry: ReturnType<typeof vi.fn>
    batchesCancel: ReturnType<typeof vi.fn>
  }
} {
  const mocks = {
    tasksList: vi.fn(),
    tasksGet: vi.fn(),
    tasksRetry: vi.fn(),
    tasksCancel: vi.fn(),
    batchesGet: vi.fn(),
    batchesRetry: vi.fn(),
    batchesCancel: vi.fn(),
  }
  const api: RapidApi = {
    tasks: {
      list: mocks.tasksList,
      get: mocks.tasksGet,
      retry: mocks.tasksRetry,
      cancel: mocks.tasksCancel,
    },
    batches: {
      get: mocks.batchesGet,
      retry: mocks.batchesRetry,
      cancel: mocks.batchesCancel,
    },
  }
  return { api, mocks }
}

let currentMockApi: ReturnType<typeof createMockApi>

vi.mock('@/features/rapid/api', () => ({
  useRapidApi: () => currentMockApi.api,
}))

// ============ 工厂辅助 ============

function makeTask(overrides: Partial<RapidTaskView> = {}): RapidTaskView {
  return {
    task_id: 'task-1',
    batch_id: null,
    parent_task_id: null,
    source_type: 'share_url',
    provider: '115',
    source_identity: 'https://115.com/s/abc',
    source_path: '/test.mkv',
    target_type: '115_normal',
    target_cid: '12345',
    status: 'pending',
    transfer_mode: null,
    material_mode: null,
    source_stage: null,
    progress_bytes: 0,
    total_bytes: 1000,
    error_code: null,
    error_message: null,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

function makeBatch(overrides: Partial<RapidBatchView> = {}): RapidBatchView {
  return {
    batch_id: 'batch-1',
    status: 'running',
    expansion_status: 'completed',
    total_count: 10,
    discovered_count: 10,
    runnable_count: 8,
    success_count: 3,
    failed_count: 1,
    skipped_count: 0,
    running_count: 4,
    cancelled_count: 0,
    total_bytes: 10000,
    processed_bytes: 5000,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

function makePage(items: RapidTaskView[], next_cursor: string | null = null): RapidTaskPage {
  return { items, next_cursor }
}

// ============ 测试主体 ============

describe('useRapidStore', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    setActivePinia(createPinia())
    currentMockApi = createMockApi()
    mockMarkSynced.mockClear()
    mockOnRefresh.mockClear()
    mockOnRefresh.mockReturnValue(vi.fn())
    mockEventSourceInstance = null
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  // 延迟导入，确保 mock 已就位
  async function getStore() {
    const { useRapidStore } = await import('@/features/rapid/store')
    return useRapidStore()
  }

  // ============ loadTasks ============

  describe('loadTasks', () => {
    it('正常加载：填充列表、标记已加载、调用 markSynced', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'success' }), makeTask({ task_id: 't2', status: 'failed' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks, 'cursor-2'))

      const store = await getStore()
      await store.loadTasks()

      expect(store.list.items).toHaveLength(2)
      expect(store.list.nextCursor).toBe('cursor-2')
      expect(store.list.loaded).toBe(true)
      expect(store.list.loading).toBe(false)
      expect(store.list.error).toBeNull()
      expect(mockMarkSynced).toHaveBeenCalled()
    })

    it('加载错误：设置 error 字段', async () => {
      currentMockApi.mocks.tasksList.mockRejectedValue(new Error('网络异常'))

      const store = await getStore()
      await store.loadTasks()

      expect(store.list.error).toBe('网络异常')
      expect(store.list.loading).toBe(false)
    })

    it('AbortError 被忽略：不设置 error', async () => {
      currentMockApi.mocks.tasksList.mockRejectedValue(new AbortError('cancelled'))

      const store = await getStore()
      await store.loadTasks()

      expect(store.list.error).toBeNull()
      expect(store.list.loading).toBe(false)
    })

    it('有运行中任务时自动启动 SSE', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // SSE 已启动
      expect(mockEventSourceInstance).not.toBeNull()
      expect(mockEventSourceInstance?.url).toBe('/api/netdisk-rapid/tasks/stream')
      store.dispose()
    })

    it('全部终态时不启动 SSE', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'success' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      expect(mockEventSourceInstance).toBeNull()
      store.dispose()
    })
  })

  // ============ setFilter ============

  describe('setFilter', () => {
    it('切换筛选后重新加载', async () => {
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([]))

      const store = await getStore()
      await store.loadTasks()
      expect(currentMockApi.mocks.tasksList).toHaveBeenCalledTimes(1)

      store.setFilter('failed')
      // setFilter 内部调用 loadTasks（异步）
      await vi.waitFor(() => {
        expect(currentMockApi.mocks.tasksList).toHaveBeenCalledTimes(2)
      })
      expect(store.list.filter).toBe('failed')
    })

    it('相同筛选不重复加载', async () => {
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([]))

      const store = await getStore()
      await store.loadTasks()

      store.setFilter('all') // 默认就是 all
      // 不应触发额外调用
      expect(currentMockApi.mocks.tasksList).toHaveBeenCalledTimes(1)
    })

    it('visibleItems 按筛选过滤', async () => {
      const tasks = [
        makeTask({ task_id: 't1', status: 'success' }),
        makeTask({ task_id: 't2', status: 'failed' }),
        makeTask({ task_id: 't3', status: 'rapiding' }),
      ]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // filter=all 显示全部
      expect(store.visibleItems).toHaveLength(3)

      // 切换到 failed
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))
      store.setFilter('failed')
      await vi.waitFor(() => {
        expect(store.list.filter).toBe('failed')
      })
      // 等待 loadTasks 完成
      await vi.waitFor(() => {
        expect(store.visibleItems).toHaveLength(1)
      })
      expect(store.visibleItems[0].task_id).toBe('t2')
    })
  })

  // ============ SSE 实时推送 ============

  describe('SSE streaming', () => {
    it('SSE 接收 task_update 事件后更新任务', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // 模拟 SSE 推送更新
      const updated = makeTask({ task_id: 't1', status: 'success' })
      mockEventSourceInstance?._emit('task_update', JSON.stringify([updated]))

      await vi.waitFor(() => {
        expect(store.list.items[0].status).toBe('success')
      })

      store.dispose()
    })

    it('SSE 接收 heartbeat 事件重置重试计数', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // 模拟心跳
      mockEventSourceInstance?._emit('heartbeat', '{}')

      // 不应有副作用，只是重置内部计数
      expect(store.list.items[0].status).toBe('rapiding')

      store.dispose()
    })

    it('SSE 连接失败 3 次后回退到轮询', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // 模拟 3 次连接失败
      mockEventSourceInstance?._emitError()
      await vi.advanceTimersByTimeAsync(1000)

      mockEventSourceInstance?._emitError()
      await vi.advanceTimersByTimeAsync(2000)

      mockEventSourceInstance?._emitError()
      await vi.advanceTimersByTimeAsync(4000)

      // 应回退到轮询模式
      currentMockApi.mocks.tasksGet.mockResolvedValue(makeTask({ task_id: 't1', status: 'success' }))
      await vi.advanceTimersByTimeAsync(2000)

      expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledWith('t1')

      store.dispose()
    })

    it('SSE 连接失败后指数退避重连', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      const firstInstance = mockEventSourceInstance

      // 第一次失败
      mockEventSourceInstance?._emitError()
      await vi.advanceTimersByTimeAsync(1000)

      // 应该创建新的 EventSource
      expect(mockEventSourceInstance).not.toBe(firstInstance)

      store.dispose()
    })

    it('dispose 时关闭 SSE 连接', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      const instance = mockEventSourceInstance
      expect(instance?.readyState).toBe(1) // OPEN

      store.dispose()

      expect(instance?.readyState).toBe(2) // CLOSED
    })
  })

  // ============ Fallback 轮询逻辑 ============

  describe('fallback polling', () => {
    it('startPolling 每 2s 轮询运行中任务', async () => {
      const tasks = [
        makeTask({ task_id: 't1', status: 'rapiding' }),
        makeTask({ task_id: 't2', status: 'success' }),
      ]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // 强制使用轮询模式（模拟 SSE 失败 3 次）
      mockEventSourceInstance?._emitError()
      await vi.advanceTimersByTimeAsync(1000)
      mockEventSourceInstance?._emitError()
      await vi.advanceTimersByTimeAsync(2000)
      mockEventSourceInstance?._emitError()
      await vi.advanceTimersByTimeAsync(4000)

      // 清除之前的调用记录
      currentMockApi.mocks.tasksGet.mockClear()

      // 第一次轮询
      currentMockApi.mocks.tasksGet.mockResolvedValue(makeTask({ task_id: 't1', status: 'rapiding' }))
      await vi.advanceTimersByTimeAsync(2000)
      expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledTimes(1)
      expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledWith('t1')

      // 第二次轮询
      currentMockApi.mocks.tasksGet.mockResolvedValue(makeTask({ task_id: 't1', status: 'rapiding' }))
      await vi.advanceTimersByTimeAsync(2000)
      expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledTimes(2)

      store.dispose()
    })

    it('任务进入终态后自动停止轮询', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // 强制使用轮询模式
      mockEventSourceInstance?._emitError()
      await vi.advanceTimersByTimeAsync(1000)
      mockEventSourceInstance?._emitError()
      await vi.advanceTimersByTimeAsync(2000)
      mockEventSourceInstance?._emitError()
      await vi.advanceTimersByTimeAsync(4000)

      // 轮询返回终态
      currentMockApi.mocks.tasksGet.mockResolvedValue(makeTask({ task_id: 't1', status: 'success' }))
      await vi.advanceTimersByTimeAsync(2000)

      // 再推进不应再调用
      currentMockApi.mocks.tasksGet.mockClear()
      await vi.advanceTimersByTimeAsync(2000)
      expect(currentMockApi.mocks.tasksGet).not.toHaveBeenCalled()

      store.dispose()
    })

    it('stopPolling 清除定时器', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      store.stopPolling()

      currentMockApi.mocks.tasksGet.mockResolvedValue(makeTask({ task_id: 't1', status: 'rapiding' }))
      await vi.advanceTimersByTimeAsync(4000)
      expect(currentMockApi.mocks.tasksGet).not.toHaveBeenCalled()

      store.dispose()
    })

    it('轮询中 API 错误不中断后续轮询', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // 强制使用轮询模式
      mockEventSourceInstance?._emitError()
      await vi.advanceTimersByTimeAsync(1000)
      mockEventSourceInstance?._emitError()
      await vi.advanceTimersByTimeAsync(2000)
      mockEventSourceInstance?._emitError()
      await vi.advanceTimersByTimeAsync(4000)

      // 清除之前的调用记录
      currentMockApi.mocks.tasksGet.mockClear()

      // 第一次轮询失败
      currentMockApi.mocks.tasksGet.mockRejectedValueOnce(new Error('timeout'))
      await vi.advanceTimersByTimeAsync(2000)

      // 第二次轮询成功
      currentMockApi.mocks.tasksGet.mockResolvedValue(makeTask({ task_id: 't1', status: 'rapiding' }))
      await vi.advanceTimersByTimeAsync(2000)
      expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledTimes(2)

      store.dispose()
    })

    it('无运行中任务时 pollRunning 直接停止', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'success' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // 手动启动轮询（虽然没有运行中任务）
      store.startPolling()
      await vi.advanceTimersByTimeAsync(2000)

      // 不应调用 get，因为没有运行中任务
      expect(currentMockApi.mocks.tasksGet).not.toHaveBeenCalled()

      store.dispose()
    })
  })

  // ============ openTask / closeDrawer ============

  describe('openTask / closeDrawer', () => {
    it('openTask 设置抽屉状态', async () => {
      const store = await getStore()
      const task = makeTask({ task_id: 't1', batch_id: null })

      await store.openTask(task)

      expect(store.drawer.open).toBe(true)
      expect(store.drawer.taskId).toBe('t1')
      expect(store.drawer.task).toEqual(task)
      expect(store.drawer.batch).toBeNull()
      expect(store.drawer.loading).toBe(false)
    })

    it('openTask 有 batch_id 时拉取批量信息', async () => {
      const batch = makeBatch({ batch_id: 'b1' })
      currentMockApi.mocks.batchesGet.mockResolvedValue(batch)

      const store = await getStore()
      const task = makeTask({ task_id: 't1', batch_id: 'b1' })

      await store.openTask(task)

      expect(currentMockApi.mocks.batchesGet).toHaveBeenCalledWith('b1')
      expect(store.drawer.batch).toEqual(batch)
      expect(store.drawer.loading).toBe(false)
    })

    it('openTask 批量拉取失败设置 drawer.error', async () => {
      currentMockApi.mocks.batchesGet.mockRejectedValue(new Error('not found'))

      const store = await getStore()
      const task = makeTask({ task_id: 't1', batch_id: 'b1' })

      await store.openTask(task)

      expect(store.drawer.error).toBe('not found')
      expect(store.drawer.loading).toBe(false)
    })

    it('openTask 批量拉取 AbortError 不设置 error', async () => {
      currentMockApi.mocks.batchesGet.mockRejectedValue(new AbortError())

      const store = await getStore()
      const task = makeTask({ task_id: 't1', batch_id: 'b1' })

      await store.openTask(task)

      expect(store.drawer.error).toBeNull()
      expect(store.drawer.loading).toBe(false)
    })

    it('closeDrawer 重置所有抽屉状态', async () => {
      const store = await getStore()
      const task = makeTask({ task_id: 't1' })
      await store.openTask(task)

      store.closeDrawer()

      expect(store.drawer.open).toBe(false)
      expect(store.drawer.taskId).toBeNull()
      expect(store.drawer.task).toBeNull()
      expect(store.drawer.batch).toBeNull()
      expect(store.drawer.error).toBeNull()
    })
  })

  // ============ retryTask ============

  describe('retryTask', () => {
    it('调用 retry API 后刷新任务状态', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'failed' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      const receipt: RapidSubmitReceipt = {
        task_id: 't1',
        kind: 'task',
        status: 'pending',
        accepted_at: '2026-01-01T00:00:01Z',
      }
      currentMockApi.mocks.tasksRetry.mockResolvedValue(receipt)
      currentMockApi.mocks.tasksGet.mockResolvedValue(makeTask({ task_id: 't1', status: 'pending' }))

      await store.retryTask('t1')

      expect(currentMockApi.mocks.tasksRetry).toHaveBeenCalledWith('t1')
      expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledWith('t1')
      expect(store.list.items[0].status).toBe('pending')
    })

    it('重试后任务运行中则启动 SSE', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'failed' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      currentMockApi.mocks.tasksRetry.mockResolvedValue({ task_id: 't1', kind: 'task', status: 'pending', accepted_at: '' })
      currentMockApi.mocks.tasksGet.mockResolvedValue(makeTask({ task_id: 't1', status: 'rapiding' }))

      await store.retryTask('t1')

      // SSE 已启动
      expect(mockEventSourceInstance).not.toBeNull()

      store.dispose()
    })

    it('retryTask 同步更新抽屉中的任务', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'failed' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()
      await store.openTask(tasks[0])

      currentMockApi.mocks.tasksRetry.mockResolvedValue({ task_id: 't1', kind: 'task', status: 'pending', accepted_at: '' })
      const freshTask = makeTask({ task_id: 't1', status: 'pending' })
      currentMockApi.mocks.tasksGet.mockResolvedValue(freshTask)

      await store.retryTask('t1')

      expect(store.drawer.task?.status).toBe('pending')
      store.dispose()
    })
  })

  // ============ cancelTask ============

  describe('cancelTask', () => {
    it('调用 cancel API 后更新任务状态', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      const cancelled = makeTask({ task_id: 't1', status: 'cancelled' })
      currentMockApi.mocks.tasksCancel.mockResolvedValue(cancelled)

      await store.cancelTask('t1')

      expect(currentMockApi.mocks.tasksCancel).toHaveBeenCalledWith('t1')
      expect(store.list.items[0].status).toBe('cancelled')
      store.dispose()
    })

    it('取消后全部终态则停止 SSE 和轮询', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      const cancelled = makeTask({ task_id: 't1', status: 'cancelled' })
      currentMockApi.mocks.tasksCancel.mockResolvedValue(cancelled)

      await store.cancelTask('t1')

      // SSE 应已关闭
      expect(mockEventSourceInstance?.readyState).toBe(2) // CLOSED

      // 轮询应已停止
      currentMockApi.mocks.tasksGet.mockClear()
      await vi.advanceTimersByTimeAsync(4000)
      expect(currentMockApi.mocks.tasksGet).not.toHaveBeenCalled()

      store.dispose()
    })

    it('cancelTask 同步更新抽屉中的任务', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()
      await store.openTask(tasks[0])

      const cancelled = makeTask({ task_id: 't1', status: 'cancelled' })
      currentMockApi.mocks.tasksCancel.mockResolvedValue(cancelled)

      await store.cancelTask('t1')

      expect(store.drawer.task?.status).toBe('cancelled')
      store.dispose()
    })
  })

  // ============ retryBatch ============

  describe('retryBatch', () => {
    it('调用 batch retry 后刷新列表', async () => {
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([]))

      const store = await getStore()
      await store.loadTasks()

      // 打开抽屉并设置 batch
      const task = makeTask({ task_id: 't1', batch_id: 'b1' })
      const batch = makeBatch({ batch_id: 'b1', status: 'failed' })
      currentMockApi.mocks.batchesGet.mockResolvedValue(batch)
      await store.openTask(task)

      const updatedBatch = makeBatch({ batch_id: 'b1', status: 'running' })
      currentMockApi.mocks.batchesRetry.mockResolvedValue(updatedBatch)
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([makeTask({ task_id: 't1', status: 'pending' })]))

      await store.retryBatch('b1')

      expect(currentMockApi.mocks.batchesRetry).toHaveBeenCalledWith('b1')
      expect(store.drawer.batch?.status).toBe('running')
      // loadTasks 被调用（初始 1 次 + retryBatch 内部 1 次）
      expect(currentMockApi.mocks.tasksList).toHaveBeenCalledTimes(2)
      store.dispose()
    })

    it('drawer 中非当前 batch 不更新 drawer.batch', async () => {
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([]))

      const store = await getStore()
      await store.loadTasks()

      // drawer.batch 为 null（未打开）
      const updatedBatch = makeBatch({ batch_id: 'b-other', status: 'running' })
      currentMockApi.mocks.batchesRetry.mockResolvedValue(updatedBatch)
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([]))

      await store.retryBatch('b-other')

      expect(store.drawer.batch).toBeNull()
      store.dispose()
    })
  })

  // ============ cancelBatch ============

  describe('cancelBatch', () => {
    it('调用 batch cancel 后刷新列表', async () => {
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([]))

      const store = await getStore()
      await store.loadTasks()

      // 打开抽屉
      const task = makeTask({ task_id: 't1', batch_id: 'b1' })
      const batch = makeBatch({ batch_id: 'b1', status: 'running' })
      currentMockApi.mocks.batchesGet.mockResolvedValue(batch)
      await store.openTask(task)

      const cancelledBatch = makeBatch({ batch_id: 'b1', status: 'cancelled' })
      currentMockApi.mocks.batchesCancel.mockResolvedValue(cancelledBatch)
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([makeTask({ task_id: 't1', status: 'cancelled' })]))

      await store.cancelBatch('b1')

      expect(currentMockApi.mocks.batchesCancel).toHaveBeenCalledWith('b1')
      expect(store.drawer.batch?.status).toBe('cancelled')
      store.dispose()
    })
  })

  // ============ dispose ============

  describe('dispose', () => {
    it('停止 SSE 和轮询并中止请求', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      const instance = mockEventSourceInstance

      store.dispose()

      // SSE 已关闭
      expect(instance?.readyState).toBe(2) // CLOSED

      // 轮询已停止
      currentMockApi.mocks.tasksGet.mockClear()
      await vi.advanceTimersByTimeAsync(4000)
      expect(currentMockApi.mocks.tasksGet).not.toHaveBeenCalled()
    })

    it('调用 offRefresh 取消监听', async () => {
      const offFn = vi.fn()
      mockOnRefresh.mockReturnValue(offFn)

      const store = await getStore()
      store.dispose()

      expect(offFn).toHaveBeenCalled()
    })
  })

  // ============ appStore.onRefresh 集成 ============

  describe('onRefresh integration', () => {
    it('注册 onRefresh 回调', async () => {
      await getStore()
      expect(mockOnRefresh).toHaveBeenCalledWith(expect.any(Function))
    })

    it('triggerRefresh 触发 loadTasks', async () => {
      let refreshCb: (() => void) | undefined
      mockOnRefresh.mockImplementation((fn: () => void) => {
        refreshCb = fn
        return vi.fn()
      })

      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([]))

      await getStore()

      // 模拟 appStore.triggerRefresh
      expect(refreshCb).toBeDefined()
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([makeTask({ task_id: 't-new', status: 'pending' })]))
      refreshCb!()

      await vi.waitFor(() => {
        expect(currentMockApi.mocks.tasksList).toHaveBeenCalled()
      })
    })
  })
})
