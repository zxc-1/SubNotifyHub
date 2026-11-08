// 网盘秒传 store 单元测试
// Mock 策略：vi.mock useRapidApi / useAppStore / useWebSocket，隔离 API 与全局状态

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { AbortError } from '@/api/errors'
import type { RapidApi } from '@/features/rapid/api'
import type {
  RapidAttemptView,
  RapidBatchView,
  RapidTaskPage,
  RapidTaskView,
  RapidSubmitReceipt,
} from '@/features/rapid/types'
import { reactive } from 'vue'
import { sectionQueries } from '@/features/rapid/utils'

// 「全部」按三区各发一次列表请求
const ALL_SECTIONS = sectionQueries('all').length

// ============ Mock useWebSocket ============

type WSHandler = (evt: {
  channel: string
  type: string
  data: Record<string, unknown>
  ts: number
}) => void

let _wsSubscriptions: Map<string, WSHandler>
let _wsState: { connected: boolean; degraded: boolean }
let _wsUnsubscribeCalls: string[]
let _wsDegradedHandlers: Set<(degraded: boolean) => void>

function resetWsMock(): void {
  _wsSubscriptions = new Map()
  _wsState = reactive({ connected: true, degraded: false })
  _wsUnsubscribeCalls = []
  _wsDegradedHandlers = new Set()
}

vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: _wsState,
    subscribe: (channel: string, handler: WSHandler) => {
      _wsSubscriptions.set(channel, handler)
      return () => {
        _wsSubscriptions.delete(channel)
        _wsUnsubscribeCalls.push(channel)
      }
    },
    unsubscribe: vi.fn(),
    onDegradedChange: (handler: (degraded: boolean) => void) => {
      _wsDegradedHandlers.add(handler)
      return () => _wsDegradedHandlers.delete(handler)
    },
  }),
}))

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
    tasksCreate: ReturnType<typeof vi.fn>
    tasksAttempts: ReturnType<typeof vi.fn>
    tasksRetry: ReturnType<typeof vi.fn>
    tasksConfirm: ReturnType<typeof vi.fn>
    tasksCancel: ReturnType<typeof vi.fn>
    tasksDelete: ReturnType<typeof vi.fn>
    batchesGet: ReturnType<typeof vi.fn>
    batchesRetry: ReturnType<typeof vi.fn>
    batchesCancel: ReturnType<typeof vi.fn>
    capabilitiesGet: ReturnType<typeof vi.fn>
    mediaResolve: ReturnType<typeof vi.fn>
  }
} {
  const mocks = {
    tasksList: vi.fn(),
    tasksGet: vi.fn(),
    tasksCreate: vi.fn(),
    tasksAttempts: vi.fn(),
    tasksRetry: vi.fn(),
    tasksConfirm: vi.fn(),
    tasksCancel: vi.fn(),
    tasksDelete: vi.fn(),
    batchesGet: vi.fn(),
    batchesRetry: vi.fn(),
    batchesCancel: vi.fn(),
    capabilitiesGet: vi.fn(),
    // 默认解析为空映射：多数用例不关心媒体装饰，但 loadTasks 会顺手触发它。
    mediaResolve: vi.fn().mockResolvedValue({ items: {} }),
  }
  const api: RapidApi = {
    tasks: {
      list: mocks.tasksList,
      get: mocks.tasksGet,
      create: mocks.tasksCreate,
      attempts: mocks.tasksAttempts,
      retry: mocks.tasksRetry,
      confirm: mocks.tasksConfirm,
      cancel: mocks.tasksCancel,
      delete: mocks.tasksDelete,
    },
    batches: {
      get: mocks.batchesGet,
      retry: mocks.batchesRetry,
      cancel: mocks.batchesCancel,
    },
    capabilities: {
      get: mocks.capabilitiesGet,
    },
    sources: { list: vi.fn(), configure: vi.fn() },
    login: { start: vi.fn(), poll: vi.fn(), cancel: vi.fn() },
    shares: { list: vi.fn(), selection: vi.fn() },
    media: {
      resolve: mocks.mediaResolve,
    },
    targets: { cloud115Folders: vi.fn() },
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
    pending_reason: null,
    pending_name: null,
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
    target_results: null,
    ...overrides,
  }
}

function makePage(items: RapidTaskView[], next_cursor: string | null = null): RapidTaskPage {
  return { items, next_cursor }
}

function makeAttempt(overrides: Partial<RapidAttemptView> = {}): RapidAttemptView {
  return {
    transfer_mode: 'target_hash_rapid',
    phase: 'target_rapid_init',
    material_mode: 'strict_rapid',
    source_stage: 'openlist',
    reason: null,
    error_code: null,
    error_message: null,
    run_no: 1,
    created_at: '2026-01-01T00:00:01Z',
    ...overrides,
  }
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
    resetWsMock()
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
      const tasks = [
        makeTask({ task_id: 't1', status: 'success' }),
        makeTask({ task_id: 't2', status: 'failed' }),
      ]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks, 'cursor-2'))

      const store = await getStore()
      await store.loadTasks()

      expect(store.list.items).toHaveLength(2)
      // 每区各自的游标
      expect(store.list.nextCursor).toEqual({ active: 'cursor-2', attention: 'cursor-2', done: 'cursor-2' })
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

    it('有运行中任务时自动启动 WebSocket 订阅', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // WebSocket 已订阅 rapid.tasks 频道
      expect(_wsSubscriptions.has('rapid.tasks')).toBe(true)
      store.dispose()
    })

    it('全部终态时不启动 WebSocket 订阅', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'success' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      expect(_wsSubscriptions.has('rapid.tasks')).toBe(false)
      store.dispose()
    })
  })

  // ============ 列表顺序与计数 ============

  describe('列表顺序与 tab 计数', () => {
    function pageWithCounts(items: RapidTaskView[], status_counts: Record<string, number>) {
      return { items, next_cursor: null, status_counts }
    }

    it('按最新在前请求（order=desc），任务多于一页时新任务不会被挤出', async () => {
      currentMockApi.mocks.tasksList.mockResolvedValue(pageWithCounts([], {}))
      const store = await getStore()

      await store.loadTasks()

      expect(currentMockApi.mocks.tasksList).toHaveBeenCalledWith(
        expect.objectContaining({ order: 'desc' }),
        expect.anything(),
      )
    })

    it('「成功」筛选同时请求 success 与 cleaned', async () => {
      currentMockApi.mocks.tasksList.mockResolvedValue(pageWithCounts([], {}))
      const store = await getStore()

      store.setFilter('success')
      await vi.waitFor(() => expect(currentMockApi.mocks.tasksList).toHaveBeenCalled())

      expect(currentMockApi.mocks.tasksList).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: 'success,cleaned' }),
        expect.anything(),
      )
    })

    it('tab 计数取后端全量 status_counts，切到「失败」后其他计数不塌陷', async () => {
      const counts = { success: 4, cleaned: 1, failed: 3, uploading: 1, hashing: 1, pending: 2, awaiting_confirmation: 1, cancelled: 2 }
      currentMockApi.mocks.tasksList.mockResolvedValue(
        pageWithCounts([makeTask({ task_id: 'f1', status: 'failed' })], counts),
      )
      const store = await getStore()

      store.setFilter('failed')
      await vi.waitFor(() => expect(store.list.loaded).toBe(true))

      // 进行中与待确认互斥：uploading + hashing + pending = 4，待确认 1 单列
      expect(store.tabCounts).toEqual({ all: 15, running: 4, waiting: 1, failed: 3, success: 5 })
    })
  })

  // ============ 分区取数 / 加载更多 ============

  describe('分区', () => {
    function pageFor(status: string | null | undefined, rows: RapidTaskView[], cursor: string | null = null) {
      const wanted = new Set(String(status ?? '').split(','))
      return { items: rows.filter((t) => wanted.has(String(t.status))), next_cursor: cursor, status_counts: {} }
    }

    it('「全部」三区各按自己的状态取数，结果按状态落区；任务换状态后自动换区', async () => {
      const rows = [
        makeTask({ task_id: 'run', status: 'uploading', created_at: '2026-01-03T00:00:00Z' }),
        makeTask({ task_id: 'fail', status: 'failed', created_at: '2026-01-02T00:00:00Z' }),
        makeTask({ task_id: 'ok', status: 'success', created_at: '2026-01-01T00:00:00Z' }),
      ]
      currentMockApi.mocks.tasksList.mockImplementation(async (params: { status?: string }) => pageFor(params.status, rows))
      const store = await getStore()

      await store.loadTasks()

      const statuses = currentMockApi.mocks.tasksList.mock.calls.map(([p]) => p.status)
      expect(statuses).toHaveLength(ALL_SECTIONS)
      expect(statuses[1]).toBe('awaiting_confirmation,failed')
      expect(statuses[2]).toBe('success,skipped,cancelled,cleaned')
      expect(store.sections.map((s) => [s.key, s.items.map((t) => t.task_id)])).toEqual([
        ['active', ['run']],
        ['attention', ['fail']],
        ['done', ['ok']],
      ])

      const handler = _wsSubscriptions.get('rapid.tasks')!
      handler({ channel: 'rapid.tasks', type: 'task.updated', data: { task: { ...rows[0], status: 'success', updated_at: '2026-01-03T00:05:00Z' } }, ts: 1 })
      expect(store.sections.map((s) => s.items.map((t) => t.task_id))).toEqual([[], ['fail'], ['run', 'ok']])
      store.dispose()
    })

    it('加载更多：带上该区的游标和状态，追加并去重，游标用完就不再有更多', async () => {
      const first = [makeTask({ task_id: 'd1', status: 'success', created_at: '2026-01-02T00:00:00Z' })]
      currentMockApi.mocks.tasksList.mockImplementation(async (params: { status?: string }) =>
        String(params.status).startsWith('success') ? pageFor(params.status, first, 'd1') : pageFor(params.status, []),
      )
      const store = await getStore()
      await store.loadTasks()
      expect(store.sections[2].hasMore).toBe(true)

      currentMockApi.mocks.tasksList.mockResolvedValueOnce(
        pageFor('success', [first[0], makeTask({ task_id: 'd2', status: 'success', created_at: '2026-01-01T00:00:00Z' })]),
      )
      await store.loadMore('done')

      expect(currentMockApi.mocks.tasksList).toHaveBeenLastCalledWith(
        expect.objectContaining({ cursor: 'd1', status: 'success,skipped,cancelled,cleaned', order: 'desc' }),
        undefined,
      )
      expect(store.sections[2].items.map((t) => t.task_id)).toEqual(['d1', 'd2'])
      expect(store.sections[2].hasMore).toBe(false)
    })

    it('加载更多在途时切了筛选，回来的旧结果丢弃', async () => {
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([makeTask({ task_id: 'd1', status: 'success' })], 'd1'))
      const store = await getStore()
      await store.loadTasks()

      let release!: (page: RapidTaskPage) => void
      currentMockApi.mocks.tasksList.mockImplementationOnce(() => new Promise<RapidTaskPage>((resolve) => (release = resolve)))
      const pending = store.loadMore('done')
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([]))
      store.setFilter('failed')
      release(makePage([makeTask({ task_id: 'stale', status: 'success' })]))
      await pending
      await vi.waitFor(() => expect(store.list.loading).toBe(false))

      expect(store.list.items.map((t) => t.task_id)).not.toContain('stale')
    })

    it('别处新建的任务（task.created）插进列表并计数；列表里没有的 task.updated 不插', async () => {
      currentMockApi.mocks.tasksList.mockResolvedValue({
        items: [makeTask({ task_id: 'run', status: 'uploading' })],
        next_cursor: null,
        status_counts: { uploading: 1 },
      })
      const store = await getStore()
      await store.loadTasks()
      const handler = _wsSubscriptions.get('rapid.tasks')!

      handler({ channel: 'rapid.tasks', type: 'task.updated', data: { task: makeTask({ task_id: 'elsewhere', status: 'hashing' }) }, ts: 1 })
      expect(store.list.items.map((t) => t.task_id)).toEqual(['run'])

      handler({ channel: 'rapid.tasks', type: 'task.created', data: { task: makeTask({ task_id: 'new', status: 'pending' }) }, ts: 2 })
      expect(store.list.items.map((t) => t.task_id).sort()).toEqual(['new', 'run'])
      expect(store.tabCounts.running).toBe(2)
      store.dispose()
    })

    it('按名字搜索：各区请求都带 q；搜索时别处新建的不匹配任务不插进列表；清空后不再带 q', async () => {
      currentMockApi.mocks.tasksList.mockResolvedValue({
        items: [makeTask({ task_id: 'dune', status: 'uploading', source_path: '/电影/Dune.2024.mkv' })],
        next_cursor: null,
        status_counts: { uploading: 1 },
      })
      const store = await getStore()
      await store.setQuery('  Dune ')
      expect(store.list.query).toBe('Dune')
      const calls = currentMockApi.mocks.tasksList.mock.calls
      expect(calls.length).toBeGreaterThan(0)
      expect(calls.every((c) => c[0]?.q === 'Dune')).toBe(true)

      const handler = _wsSubscriptions.get('rapid.tasks')!
      handler({ channel: 'rapid.tasks', type: 'task.created', data: { task: makeTask({ task_id: 'other', status: 'pending', source_path: '/下载/Oppenheimer.mkv' }) }, ts: 1 })
      handler({ channel: 'rapid.tasks', type: 'task.created', data: { task: makeTask({ task_id: 'dune2', status: 'pending', source_path: '/电影/DUNE.Part.Two.mkv' }) }, ts: 2 })
      expect(store.list.items.map((t) => t.task_id).sort()).toEqual(['dune', 'dune2'])

      const before = calls.length
      await store.setQuery('Dune')
      expect(calls.length).toBe(before)
      await store.setQuery('')
      expect(calls.length).toBeGreaterThan(before)
      expect(calls.slice(before).every((c) => !('q' in (c[0] ?? {})))).toBe(true)
      store.dispose()
    })

    it('进行中有批量子任务时取批量视图；子任务换状态后重取', async () => {
      const child = makeTask({ task_id: 'e4', batch_id: 'b1', status: 'uploading' })
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([child]))
      currentMockApi.mocks.batchesGet.mockResolvedValue(makeBatch({ batch_id: 'b1', success_count: 2 }))
      const store = await getStore()

      await store.loadTasks()
      await vi.waitFor(() => expect(store.batchViews.b1?.success_count).toBe(2))
      expect(currentMockApi.mocks.batchesGet).toHaveBeenCalledTimes(1)

      _wsSubscriptions.get('rapid.tasks')!({ channel: 'rapid.tasks', type: 'task.updated', data: { task: { ...child, status: 'success' } }, ts: 1 })
      await vi.waitFor(() => expect(currentMockApi.mocks.batchesGet).toHaveBeenCalledTimes(2))
      store.dispose()
    })
  })

  // ============ 媒体信息装饰 ============

  describe('media 装饰加载', () => {
    // loadMediaFor 是 fire-and-forget，等 loadTasks 返回后还要冲刷两层微任务
    async function flushMicrotasks() {
      await Promise.resolve()
      await Promise.resolve()
      await Promise.resolve()
    }

    it('loadTasks 后按 task_id+文件名批量解析，并入 media 映射', async () => {
      const tasks = [
        makeTask({ task_id: 't1', status: 'success', source_path: '/m/Dune.2024.mkv' }),
        makeTask({ task_id: 't2', status: 'failed', source_path: '/m/notes.txt' }),
      ]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))
      currentMockApi.mocks.mediaResolve.mockResolvedValue({
        items: {
          t1: {
            matched: true,
            kind: 'movie',
            title: '沙丘2',
            year: 2024,
            rating: 8.2,
            poster_url: '/poster_cache/p.jpg',
            backdrop_url: null,
          },
        },
      })

      const store = await getStore()
      await store.loadTasks()
      await flushMicrotasks()

      expect(currentMockApi.mocks.mediaResolve).toHaveBeenCalledWith([
        { key: 't1', name: 'Dune.2024.mkv' },
        { key: 't2', name: 'notes.txt' },
      ])
      expect(store.media.t1?.title).toBe('沙丘2')
      expect(store.media.t2).toBeUndefined()
    })

    it('解析失败静默：不影响列表状态，下次 loadTasks 可重试', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'success' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))
      currentMockApi.mocks.mediaResolve.mockRejectedValueOnce(new Error('tmdb down'))
      const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {})

      const store = await getStore()
      await store.loadTasks()
      await flushMicrotasks()

      expect(store.list.error).toBeNull()
      expect(store.media.t1).toBeUndefined()

      currentMockApi.mocks.mediaResolve.mockResolvedValue({ items: {} })
      await store.loadTasks()
      await flushMicrotasks()

      expect(currentMockApi.mocks.mediaResolve).toHaveBeenCalledTimes(2)
      warnSpy.mockRestore()
    })

    it('已请求过的任务不重复解析', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'success' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))
      currentMockApi.mocks.mediaResolve.mockResolvedValue({ items: {} })

      const store = await getStore()
      await store.loadTasks()
      await flushMicrotasks()
      await store.loadTasks()
      await flushMicrotasks()

      expect(currentMockApi.mocks.mediaResolve).toHaveBeenCalledTimes(1)
    })
  })

  // ============ setFilter ============

  describe('setFilter', () => {
    it('切换筛选后重新加载', async () => {
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([]))

      const store = await getStore()
      await store.loadTasks()
      expect(currentMockApi.mocks.tasksList).toHaveBeenCalledTimes(ALL_SECTIONS)

      store.setFilter('failed')
      // setFilter 内部调用 loadTasks（异步）；单个筛选只取一个区
      await vi.waitFor(() => {
        expect(currentMockApi.mocks.tasksList).toHaveBeenCalledTimes(ALL_SECTIONS + 1)
      })
      expect(currentMockApi.mocks.tasksList).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: 'failed' }),
        expect.anything(),
      )
      expect(store.list.filter).toBe('failed')
    })

    it('相同筛选不重复加载', async () => {
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([]))

      const store = await getStore()
      await store.loadTasks()

      store.setFilter('all') // 默认就是 all
      // 不应触发额外调用
      expect(currentMockApi.mocks.tasksList).toHaveBeenCalledTimes(ALL_SECTIONS)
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

  // ============ WebSocket 实时推送 ============

  describe('WebSocket streaming', () => {
    it('WS 接收 task.updated 事件后更新任务', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // 模拟 WS 推送更新
      const handler = _wsSubscriptions.get('rapid.tasks')!
      handler({
        channel: 'rapid.tasks',
        type: 'task.updated',
        data: { task: makeTask({ task_id: 't1', status: 'success' }) },
        ts: 1,
      })

      await vi.waitFor(() => {
        expect(store.list.items[0].status).toBe('success')
      })

      store.dispose()
    })

    it('WS patch 当前抽屉任务后刷新尝试轨迹', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))
      currentMockApi.mocks.tasksAttempts
        .mockResolvedValueOnce([makeAttempt({ phase: 'target_rapid_init' })])
        .mockResolvedValueOnce([
          makeAttempt({ phase: 'target_rapid_init' }),
          makeAttempt({ phase: 'target_sign_check' }),
        ])

      const store = await getStore()
      await store.loadTasks()
      await store.openTask(tasks[0])
      await vi.waitFor(() => expect(store.drawer.attempts).toHaveLength(1))

      const handler = _wsSubscriptions.get('rapid.tasks')!
      handler({
        channel: 'rapid.tasks',
        type: 'task.updated',
        data: { task: makeTask({ task_id: 't1', status: 'success' }) },
        ts: 1,
      })

      await vi.waitFor(() => expect(currentMockApi.mocks.tasksAttempts).toHaveBeenCalledTimes(2))
      expect(store.drawer.attempts.map((a) => a.phase)).toEqual([
        'target_rapid_init',
        'target_sign_check',
      ])

      store.dispose()
    })

    it('WS 健康但业务事件静默时仍每 2s 校准活跃任务', async () => {
      const initial = makeTask({
        task_id: 't1',
        status: 'hashing',
        progress_bytes: 50_331_648,
        total_bytes: 2_111_126_885,
      })
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([initial]))
      currentMockApi.mocks.tasksGet.mockResolvedValue({
        ...initial,
        progress_bytes: 1_073_741_824,
        updated_at: '2026-01-01T00:00:02Z',
      })

      const store = await getStore()
      await store.loadTasks()
      expect(_wsState.degraded).toBe(false)

      await vi.advanceTimersByTimeAsync(2000)

      expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledWith('t1')
      expect(store.list.items[0].progress_bytes).toBe(1_073_741_824)

      store.dispose()
    })

    it('移动任务在 WS 静默时仍同步列表和详情进度', async () => {
      const initial = makeTask({
        task_id: 'move-1',
        status: 'moving',
        transfer_mode: 'openlist_move',
        progress_bytes: 50_331_648,
        total_bytes: 2_111_126_885,
      })
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([initial]))
      currentMockApi.mocks.tasksAttempts.mockResolvedValue([])
      currentMockApi.mocks.tasksGet.mockResolvedValue({
        ...initial,
        progress_bytes: 1_073_741_824,
        updated_at: '2026-01-01T00:00:02Z',
      })

      const store = await getStore()
      await store.loadTasks()
      await store.openTask(initial)
      await vi.advanceTimersByTimeAsync(2000)

      expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledWith('move-1')
      expect(store.list.items[0].progress_bytes).toBe(1_073_741_824)
      expect(store.drawer.task?.progress_bytes).toBe(1_073_741_824)

      store.dispose()
    })

    it('校准进度同时更新列表和当前详情且不重复加载 attempts', async () => {
      const initial = makeTask({
        task_id: 't1',
        status: 'hashing',
        progress_bytes: 50_331_648,
        total_bytes: 2_111_126_885,
      })
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage([initial]))
      currentMockApi.mocks.tasksAttempts.mockResolvedValue([
        makeAttempt({ phase: 'source_metadata_bridge' }),
      ])
      currentMockApi.mocks.tasksGet.mockResolvedValue({
        ...initial,
        progress_bytes: 1_073_741_824,
        updated_at: '2026-01-01T00:00:02Z',
      })

      const store = await getStore()
      await store.loadTasks()
      await store.openTask(initial)
      await vi.waitFor(() => expect(currentMockApi.mocks.tasksAttempts).toHaveBeenCalledTimes(1))

      await vi.advanceTimersByTimeAsync(2000)

      expect(store.list.items[0].progress_bytes).toBe(1_073_741_824)
      expect(store.drawer.task?.progress_bytes).toBe(1_073_741_824)
      expect(currentMockApi.mocks.tasksAttempts).toHaveBeenCalledTimes(1)

      store.dispose()
    })

    it('dispose 时取消 WS 订阅', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      expect(_wsSubscriptions.has('rapid.tasks')).toBe(true)

      store.dispose()

      expect(_wsUnsubscribeCalls).toContain('rapid.tasks')
    })
  })

  // ============ 活跃任务校准轮询 ============

  describe('active task polling', () => {
    it('每 2s 只轮询运行中任务', async () => {
      const tasks = [
        makeTask({ task_id: 't1', status: 'rapiding' }),
        makeTask({ task_id: 't2', status: 'success' }),
      ]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // 清除之前的调用记录
      currentMockApi.mocks.tasksGet.mockClear()

      // 第一次轮询
      currentMockApi.mocks.tasksGet.mockResolvedValue(
        makeTask({ task_id: 't1', status: 'rapiding' }),
      )
      await vi.advanceTimersByTimeAsync(2000)
      expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledTimes(1)
      expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledWith('t1')

      // 第二次轮询
      currentMockApi.mocks.tasksGet.mockResolvedValue(
        makeTask({ task_id: 't1', status: 'rapiding' }),
      )
      await vi.advanceTimersByTimeAsync(2000)
      expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledTimes(2)

      store.dispose()
    })

    it('任务进入终态后自动停止轮询和 WebSocket', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // 轮询返回终态
      currentMockApi.mocks.tasksGet.mockResolvedValue(
        makeTask({ task_id: 't1', status: 'success' }),
      )
      await vi.advanceTimersByTimeAsync(2000)
      expect(_wsUnsubscribeCalls).toContain('rapid.tasks')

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

      currentMockApi.mocks.tasksGet.mockResolvedValue(
        makeTask({ task_id: 't1', status: 'rapiding' }),
      )
      await vi.advanceTimersByTimeAsync(4000)
      expect(currentMockApi.mocks.tasksGet).not.toHaveBeenCalled()

      store.dispose()
    })

    it('轮询中 API 错误不中断后续轮询', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      // 清除之前的调用记录
      currentMockApi.mocks.tasksGet.mockClear()

      // 第一次轮询失败
      currentMockApi.mocks.tasksGet.mockRejectedValueOnce(new Error('timeout'))
      await vi.advanceTimersByTimeAsync(2000)

      // 第二次轮询成功
      currentMockApi.mocks.tasksGet.mockResolvedValue(
        makeTask({ task_id: 't1', status: 'rapiding' }),
      )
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

  describe('deleteTask', () => {
    async function loadDeleteFixture() {
      const tasks = [
        makeTask({ task_id: 't1', status: 'failed', source_path: '/m/DeleteMe.mkv' }),
        makeTask({ task_id: 't2', status: 'success', source_path: '/m/KeepMe.mkv' }),
      ]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))
      currentMockApi.mocks.tasksAttempts.mockResolvedValue([makeAttempt()])
      currentMockApi.mocks.mediaResolve.mockResolvedValue({
        items: {
          t1: {
            matched: true,
            kind: 'movie',
            title: 'Delete Me',
            year: 2026,
            rating: 7.2,
            poster_url: null,
            backdrop_url: null,
          },
        },
      })
      const store = await getStore()
      await store.loadTasks()
      await vi.waitFor(() => expect(store.media.t1?.title).toBe('Delete Me'))
      await store.openTask(tasks[0])
      await vi.waitFor(() => expect(store.drawer.attempts).toHaveLength(1))
      return store
    }

    it('成功后移除列表、media 并关闭当前抽屉', async () => {
      const store = await loadDeleteFixture()
      currentMockApi.mocks.tasksDelete.mockResolvedValue({ task_id: 't1', deleted: true })

      await store.deleteTask('t1')

      expect(currentMockApi.mocks.tasksDelete).toHaveBeenCalledWith('t1')
      expect(store.list.items.map((task) => task.task_id)).toEqual(['t2'])
      expect(store.visibleItems.map((task) => task.task_id)).toEqual(['t2'])
      expect(store.media.t1).toBeUndefined()
      expect(store.drawer.open).toBe(false)
      expect(store.drawer.taskId).toBeNull()
    })

    it('API 失败时保留列表、media 和抽屉', async () => {
      const store = await loadDeleteFixture()
      currentMockApi.mocks.tasksDelete.mockRejectedValue(new Error('delete failed'))

      await expect(store.deleteTask('t1')).rejects.toThrow('delete failed')

      expect(store.list.items.map((task) => task.task_id)).toEqual(['t1', 't2'])
      expect(store.media.t1?.title).toBe('Delete Me')
      expect(store.drawer.open).toBe(true)
      expect(store.drawer.taskId).toBe('t1')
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
      currentMockApi.mocks.tasksGet.mockResolvedValue(
        makeTask({ task_id: 't1', status: 'pending' }),
      )

      await store.retryTask('t1')

      expect(currentMockApi.mocks.tasksRetry).toHaveBeenCalledWith('t1')
      expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledWith('t1')
      expect(store.list.items[0].status).toBe('pending')
    })

    it('重试后任务运行中则启动 WebSocket 订阅', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'failed' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      currentMockApi.mocks.tasksRetry.mockResolvedValue({
        task_id: 't1',
        kind: 'task',
        status: 'pending',
        accepted_at: '',
      })
      currentMockApi.mocks.tasksGet.mockResolvedValue(
        makeTask({ task_id: 't1', status: 'rapiding' }),
      )

      await store.retryTask('t1')

      // WebSocket 已订阅
      expect(_wsSubscriptions.has('rapid.tasks')).toBe(true)

      store.dispose()
    })

    it('retryTask 同步更新抽屉中的任务', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'failed' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()
      await store.openTask(tasks[0])

      currentMockApi.mocks.tasksRetry.mockResolvedValue({
        task_id: 't1',
        kind: 'task',
        status: 'pending',
        accepted_at: '',
      })
      const freshTask = makeTask({ task_id: 't1', status: 'pending' })
      currentMockApi.mocks.tasksGet.mockResolvedValue(freshTask)

      await store.retryTask('t1')

      expect(store.drawer.task?.status).toBe('pending')
      store.dispose()
    })

    it('retryTask 在当前抽屉打开时刷新尝试轨迹', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'failed' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))
      currentMockApi.mocks.tasksAttempts
        .mockResolvedValueOnce([makeAttempt({ phase: 'target_rapid_init' })])
        .mockResolvedValueOnce([
          makeAttempt({ phase: 'target_rapid_init' }),
          makeAttempt({ phase: 'target_sign_check' }),
        ])

      const store = await getStore()
      await store.loadTasks()
      await store.openTask(tasks[0])
      await vi.waitFor(() => expect(store.drawer.attempts).toHaveLength(1))

      currentMockApi.mocks.tasksRetry.mockResolvedValue({
        task_id: 't1',
        kind: 'task',
        status: 'pending',
        accepted_at: '',
      })
      currentMockApi.mocks.tasksGet.mockResolvedValue(
        makeTask({ task_id: 't1', status: 'pending' }),
      )

      await store.retryTask('t1')

      await vi.waitFor(() => expect(currentMockApi.mocks.tasksAttempts).toHaveBeenCalledTimes(2))
      expect(currentMockApi.mocks.tasksAttempts).toHaveBeenLastCalledWith('t1')
      expect(store.drawer.attempts.map((a) => a.phase)).toEqual([
        'target_rapid_init',
        'target_sign_check',
      ])
      store.dispose()
    })
  })

  // ============ cancelTask ============

  describe('confirmTask', () => {
    it('确认后刷新等待任务和尝试轨迹并恢复实时更新', async () => {
      const tasks = [
        makeTask({
          task_id: 't1',
          status: 'awaiting_confirmation',
          pending_reason: 'legacy_confirmation',
        }),
      ]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))
      currentMockApi.mocks.tasksAttempts
        .mockResolvedValueOnce([makeAttempt({ phase: 'await_confirmation' })])
        .mockResolvedValueOnce([
          makeAttempt({ phase: 'await_confirmation' }),
          makeAttempt({ phase: 'confirm', run_no: 2 }),
        ])

      const store = await getStore()
      await store.loadTasks()
      await store.openTask(tasks[0])
      await vi.waitFor(() => expect(store.drawer.attempts).toHaveLength(1))

      currentMockApi.mocks.tasksConfirm.mockResolvedValue({
        task_id: 't1',
        kind: 'task',
        status: 'pending',
        accepted_at: '2026-01-01T00:00:01Z',
      })
      currentMockApi.mocks.tasksGet.mockResolvedValue(
        makeTask({ task_id: 't1', status: 'pending', pending_reason: null }),
      )

      await store.confirmTask('t1')

      expect(currentMockApi.mocks.tasksConfirm).toHaveBeenCalledWith('t1')
      expect(currentMockApi.mocks.tasksGet).toHaveBeenCalledWith('t1')
      expect(store.list.items[0].status).toBe('pending')
      expect(store.drawer.task?.status).toBe('pending')
      await vi.waitFor(() => expect(currentMockApi.mocks.tasksAttempts).toHaveBeenCalledTimes(2))
      expect(store.drawer.attempts.at(-1)?.phase).toBe('confirm')
      expect(_wsSubscriptions.has('rapid.tasks')).toBe(true)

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

    it('取消后全部终态则停止 WebSocket 订阅和轮询', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      const cancelled = makeTask({ task_id: 't1', status: 'cancelled' })
      currentMockApi.mocks.tasksCancel.mockResolvedValue(cancelled)

      await store.cancelTask('t1')

      // WebSocket 应已取消订阅
      expect(_wsUnsubscribeCalls).toContain('rapid.tasks')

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

    it('cancelTask 在当前抽屉打开时刷新尝试轨迹', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))
      currentMockApi.mocks.tasksAttempts
        .mockResolvedValueOnce([makeAttempt({ phase: 'target_rapid_init' })])
        .mockResolvedValueOnce([
          makeAttempt({ phase: 'target_rapid_init' }),
          makeAttempt({ phase: 'cleanup' }),
        ])

      const store = await getStore()
      await store.loadTasks()
      await store.openTask(tasks[0])
      await vi.waitFor(() => expect(store.drawer.attempts).toHaveLength(1))

      const cancelled = makeTask({ task_id: 't1', status: 'cancelled' })
      currentMockApi.mocks.tasksCancel.mockResolvedValue(cancelled)

      await store.cancelTask('t1')

      await vi.waitFor(() => expect(currentMockApi.mocks.tasksAttempts).toHaveBeenCalledTimes(2))
      expect(currentMockApi.mocks.tasksAttempts).toHaveBeenLastCalledWith('t1')
      expect(store.drawer.attempts.map((a) => a.phase)).toEqual(['target_rapid_init', 'cleanup'])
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
      currentMockApi.mocks.tasksList.mockResolvedValue(
        makePage([makeTask({ task_id: 't1', status: 'pending' })]),
      )

      await store.retryBatch('b1')

      expect(currentMockApi.mocks.batchesRetry).toHaveBeenCalledWith('b1')
      expect(store.drawer.batch?.status).toBe('running')
      // loadTasks 被调用（初始 1 次 + retryBatch 内部 1 次），每次「全部」三区各一个请求
      expect(currentMockApi.mocks.tasksList).toHaveBeenCalledTimes(ALL_SECTIONS * 2)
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
      currentMockApi.mocks.tasksList.mockResolvedValue(
        makePage([makeTask({ task_id: 't1', status: 'cancelled' })]),
      )

      await store.cancelBatch('b1')

      expect(currentMockApi.mocks.batchesCancel).toHaveBeenCalledWith('b1')
      expect(store.drawer.batch?.status).toBe('cancelled')
      store.dispose()
    })
  })

  // ============ dispose ============

  describe('dispose', () => {
    it('停止 WebSocket 订阅和轮询并中止请求', async () => {
      const tasks = [makeTask({ task_id: 't1', status: 'rapiding' })]
      currentMockApi.mocks.tasksList.mockResolvedValue(makePage(tasks))

      const store = await getStore()
      await store.loadTasks()

      store.dispose()

      // WebSocket 已取消订阅
      expect(_wsUnsubscribeCalls).toContain('rapid.tasks')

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
      currentMockApi.mocks.tasksList.mockResolvedValue(
        makePage([makeTask({ task_id: 't-new', status: 'pending' })]),
      )
      refreshCb!()

      await vi.waitFor(() => {
        expect(currentMockApi.mocks.tasksList).toHaveBeenCalled()
      })
    })
  })
})
