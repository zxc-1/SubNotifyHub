// Dedup store 单元测试
// Mock 策略：vi.mock useDedupApi / useAppStore / useWebSocket，隔离 API 与全局状态

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { AbortError } from '@/api/errors'
import type { DedupApi, GroupListItem, GroupDetail, ScanStatus } from '@/features/dedup/api'
import { reactive } from 'vue'

// ============ Mock useWebSocket ============

type WSHandler = (evt: {
  channel: string
  type: string
  data: Record<string, unknown>
  ts: number
}) => void

let _wsSubscriptions: Map<string, WSHandler>
let _wsState: { connected: boolean; degraded: boolean }
let _wsDegradedHandlers: Set<(degraded: boolean) => void>

function resetWsMock(): void {
  _wsSubscriptions = new Map()
  _wsState = reactive({ connected: true, degraded: false })
  _wsDegradedHandlers = new Set()
}

vi.mock('@/composables/useWebSocket', () => ({
  useWebSocket: () => ({
    state: _wsState,
    subscribe: (channel: string, handler: WSHandler) => {
      _wsSubscriptions.set(channel, handler)
      return () => {
        _wsSubscriptions.delete(channel)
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
function createMockApi() {
  const mocks = {
    scanStart: vi.fn(),
    scanActive: vi.fn(),
    scanStatus: vi.fn(),
    scanCancel: vi.fn(),
    groupsList: vi.fn(),
    groupsDetail: vi.fn(),
    cleanPreview: vi.fn(),
    cleanExecute: vi.fn(),
    monitorConfig: vi.fn(),
    monitorSaveConfig: vi.fn(),
    monitorLogs: vi.fn(),
  }

  const api = {
    scan: {
      start: mocks.scanStart,
      active: mocks.scanActive,
      status: mocks.scanStatus,
      cancel: mocks.scanCancel,
      pause: vi.fn(),
      resume: vi.fn(),
    },
    groups: {
      list: mocks.groupsList,
      detail: mocks.groupsDetail,
    },
    files: {
      detail: vi.fn(),
      recommend: vi.fn(),
      clean: vi.fn(),
      thumbnailUrl: vi.fn(),
    },
    clean: {
      preview: mocks.cleanPreview,
      execute: mocks.cleanExecute,
      batch: vi.fn(),
    },
    monitor: {
      config: mocks.monitorConfig,
      saveConfig: mocks.monitorSaveConfig,
      logs: mocks.monitorLogs,
      logDetail: vi.fn(),
      keepNew: vi.fn(),
      keepOld: vi.fn(),
      merge: vi.fn(),
      ignore: vi.fn(),
      logsBatch: vi.fn(),
    },
    notify: {
      config: vi.fn(),
      saveConfig: vi.fn(),
    },
    operations: {
      list: vi.fn(),
      detail: vi.fn(),
      undo: vi.fn(),
    },
    pending: {
      list: vi.fn(),
      approve: vi.fn(),
      reject: vi.fn(),
      batchApprove: vi.fn(),
      batchReject: vi.fn(),
    },
    schedule: {
      config: vi.fn(),
      saveConfig: vi.fn(),
      status: vi.fn(),
      trigger: vi.fn(),
    },
    sources: {
      cloud115Folders: vi.fn(),
      cloud115DownPaths: vi.fn(),
      embyLibraries: vi.fn(),
    },
    templates: {
      list: vi.fn(),
      active: vi.fn(),
      setActive: vi.fn(),
      save: vi.fn(),
      remove: vi.fn(),
    },
    config: {
      get: vi.fn(),
      status: vi.fn(),
    },
    selectPreview: vi.fn(),
    exportSummary: vi.fn(),
    exportCsv: vi.fn(),
  }

  return { api: api as unknown as DedupApi, mocks }
}

let currentMockApi: ReturnType<typeof createMockApi>

vi.mock('@/features/dedup/api', () => ({
  useDedupApi: () => currentMockApi.api,
}))

// ============ 工厂辅助 ============

function makeGroupItem(overrides: Partial<GroupListItem> = {}): GroupListItem {
  return {
    group_id: 'g1',
    file_count: 3,
    total_size: 3000000,
    reclaimable_size: 2000000,
    match_type: 'exact',
    media_type: 'movie',
    media_title: 'Test Movie',
    representative_title: 'Test Movie',
    ...overrides,
  }
}

function makeGroupDetail(overrides: Partial<GroupDetail> = {}): GroupDetail {
  return {
    group_id: 'g1',
    file_count: 2,
    total_size: 2000000,
    reclaimable_size: 1000000,
    files: [
      { file_id: 'f1', path: '/a/movie.mkv', size: 1000000, recommend: 'keep' },
      { file_id: 'f2', path: '/b/movie.mkv', size: 1000000, recommend: 'remove' },
    ],
    ...overrides,
  }
}

function makeScanStatus(overrides: Partial<ScanStatus> = {}): ScanStatus {
  return {
    task_id: 'scan-1',
    status: 'running',
    target: 'all',
    total: 100,
    scanned: 50,
    found_groups: 5,
    current_path: '/media/movies',
    started_at: Date.now() / 1000,
    ...overrides,
  }
}

// ============ 测试主体 ============

const { useDedupStore } = await import('@/features/dedup/store')

describe('useDedupStore', () => {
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
  })

  // ============ loadGroups ============

  describe('loadGroups', () => {
    it('正常加载：填充 items、total、kpi', async () => {
      const items = [
        makeGroupItem({ group_id: 'g1' }),
        makeGroupItem({ group_id: 'g2', file_count: 5 }),
      ]
      currentMockApi.mocks.groupsList.mockResolvedValue({ items, total: 2, page: 1, page_size: 50 })

      const store = useDedupStore()
      await store.loadGroups()

      expect(store.groups.items).toHaveLength(2)
      expect(store.groups.total).toBe(2)
      expect(store.groups.loading).toBe(false)
      expect(store.groups.error).toBeNull()
      expect(store.ready).toBe(true)
      expect(store.kpi.groups).toBe(2)
      expect(mockMarkSynced).toHaveBeenCalled()
    })

    it('加载错误：设置 error 字段', async () => {
      currentMockApi.mocks.groupsList.mockRejectedValue(new Error('服务器错误'))

      const store = useDedupStore()
      await store.loadGroups()

      expect(store.groups.error).toBe('服务器错误')
      expect(store.groups.loading).toBe(false)
    })

    it('AbortError 被忽略：不设置 error', async () => {
      currentMockApi.mocks.groupsList.mockRejectedValue(new AbortError('cancelled'))

      const store = useDedupStore()
      await store.loadGroups()

      expect(store.groups.error).toBeNull()
      expect(store.groups.loading).toBe(false)
    })

    it('分页：setGroupsPage 更新 page 并重新加载', async () => {
      currentMockApi.mocks.groupsList.mockResolvedValue({
        items: [],
        total: 100,
        page: 1,
        page_size: 50,
      })

      const store = useDedupStore()
      await store.loadGroups()

      currentMockApi.mocks.groupsList.mockResolvedValue({
        items: [],
        total: 100,
        page: 2,
        page_size: 50,
      })
      store.setGroupsPage(2)

      expect(store.groups.page).toBe(2)
      await vi.waitFor(() => {
        expect(currentMockApi.mocks.groupsList).toHaveBeenCalledTimes(2)
      })
    })

    it('排序：setGroupsSort 更新 sort 并重新加载', async () => {
      currentMockApi.mocks.groupsList.mockResolvedValue({
        items: [],
        total: 0,
        page: 1,
        page_size: 50,
      })

      const store = useDedupStore()
      await store.loadGroups()

      store.setGroupsSort('file_count:desc')

      expect(store.groups.sort).toBe('file_count:desc')
      await vi.waitFor(() => {
        expect(currentMockApi.mocks.groupsList).toHaveBeenCalledTimes(2)
      })
    })

    it('筛选：setGroupsFilter 重置 page 并重新加载', async () => {
      currentMockApi.mocks.groupsList.mockResolvedValue({
        items: [],
        total: 0,
        page: 1,
        page_size: 50,
      })

      const store = useDedupStore()
      store.groups.page = 3
      store.setGroupsFilter('media_type', 'movie')

      expect(store.groups.page).toBe(1)
      expect(store.groups.filters.media_type).toBe('movie')
      await vi.waitFor(() => {
        expect(currentMockApi.mocks.groupsList).toHaveBeenCalled()
      })
    })

    it('kpi 统计 files 和 reclaimable', async () => {
      const items = [
        makeGroupItem({ file_count: 3, reclaimable_size: 1000 }),
        makeGroupItem({ group_id: 'g2', file_count: 5, reclaimable_size: 2000 }),
      ]
      currentMockApi.mocks.groupsList.mockResolvedValue({ items, total: 2, page: 1, page_size: 50 })

      const store = useDedupStore()
      await store.loadGroups()

      expect(store.kpi.files).toBe(8)
      expect(store.kpi.reclaimable).toBe(3000)
    })

    it('加载列表和打开详情使用同一个扫描 task_id，避免并发扫描后 group_id 漂移', async () => {
      const items = [makeGroupItem({ group_id: 'g-from-scan-1' })]
      currentMockApi.mocks.groupsList.mockResolvedValue({ items, total: 1, page: 1, page_size: 50 })
      currentMockApi.mocks.groupsDetail.mockResolvedValue(
        makeGroupDetail({ group_id: 'g-from-scan-1' }),
      )

      const store = useDedupStore()
      store.scan.task_id = 'scan-1'
      await store.loadGroups()

      // 模拟列表展示后另一个扫描变成当前任务；详情仍应使用列表自己的快照。
      store.scan.task_id = 'scan-2'
      await store.openGroup('g-from-scan-1')

      expect(currentMockApi.mocks.groupsList).toHaveBeenCalledWith(
        expect.objectContaining({ task_id: 'scan-1' }),
      )
      expect(currentMockApi.mocks.groupsDetail).toHaveBeenCalledWith('g-from-scan-1', 'scan-1')
    })

    it('扫描进行中改筛选时继续查当前快照，不带运行中任务的 task_id', async () => {
      // 运行中的扫描还没建好索引，用它的 task_id 查只会拿到空列表，网格误显「没有发现重复」。
      currentMockApi.mocks.groupsList.mockResolvedValue({
        items: [makeGroupItem()],
        total: 1,
        page: 1,
        page_size: 50,
        task_id: 'scan-prev',
      })
      const store = useDedupStore()
      await store.loadGroups()
      expect(store.groups.task_id).toBe('scan-prev')

      store.scan.status = 'running'
      store.scan.task_id = 'scan-running'
      store.setGroupsFilter('media_type', 'movie')
      await vi.runAllTicks()
      await Promise.resolve()

      expect(currentMockApi.mocks.groupsList).toHaveBeenLastCalledWith(
        expect.objectContaining({ media_type: 'movie', task_id: 'scan-prev' }),
      )
    })

    it('没有活动扫描时使用列表响应的 task_id 打开详情', async () => {
      const items = [makeGroupItem({ group_id: 'g-from-latest' })]
      currentMockApi.mocks.groupsList.mockResolvedValue({
        items,
        total: 1,
        page: 1,
        page_size: 50,
        task_id: 'latest-scan',
      })
      currentMockApi.mocks.groupsDetail.mockResolvedValue(makeGroupDetail({ group_id: 'g-from-latest' }))

      const store = useDedupStore()
      await store.loadGroups()
      await store.openGroup('g-from-latest')

      expect(currentMockApi.mocks.groupsList).toHaveBeenCalledWith(
        expect.objectContaining({ task_id: undefined }),
      )
      expect(currentMockApi.mocks.groupsDetail).toHaveBeenCalledWith('g-from-latest', 'latest-scan')
    })
  })

  // ============ monitor logs ============

  describe('monitor logs', () => {
    it('按所选时间范围请求日志：发 range + limit（后端不认 page / page_size）', async () => {
      currentMockApi.mocks.monitorLogs.mockResolvedValue({ items: [], total: 0 })
      const store = useDedupStore()

      store.setMonitorRange('7d')
      await Promise.resolve()

      expect(currentMockApi.mocks.monitorLogs).toHaveBeenLastCalledWith({ range: '7d', limit: 200 })
    })
  })

  // ============ startScan / cancelScan ============

  describe('startScan / cancelScan', () => {
    it('startScan 成功：更新 scan 状态并启动轮询', async () => {
      const status = makeScanStatus({ status: 'running', task_id: 'scan-1' })
      currentMockApi.mocks.scanStart.mockResolvedValue(status)

      const store = useDedupStore()
      await store.startScan('all')

      expect(store.scan.status).toBe('running')
      expect(store.scan.task_id).toBe('scan-1')
      expect(store.scan.total).toBe(100)
      expect(store.scan.scanned).toBe(50)

      store.stopScanPolling()
    })

    it('startScan 失败：设置 error 状态', async () => {
      currentMockApi.mocks.scanStart.mockRejectedValue(new Error('扫描启动失败'))

      const store = useDedupStore()
      await expect(store.startScan('all')).rejects.toThrow('扫描启动失败')

      expect(store.scan.status).toBe('error')
    })

    it('cancelScan 调用 API 并刷新状态', async () => {
      currentMockApi.mocks.scanStart.mockResolvedValue(makeScanStatus({ task_id: 'scan-1' }))
      currentMockApi.mocks.scanCancel.mockResolvedValue({ ok: true })
      currentMockApi.mocks.scanActive.mockResolvedValue({ active: false })

      const store = useDedupStore()
      await store.startScan('all')
      await store.cancelScan()

      expect(currentMockApi.mocks.scanCancel).toHaveBeenCalledWith('scan-1')
      expect(currentMockApi.mocks.scanActive).toHaveBeenCalled()
    })

    it('cancelScan 无 task_id 时不调用 API', async () => {
      const store = useDedupStore()
      await store.cancelScan()

      expect(currentMockApi.mocks.scanCancel).not.toHaveBeenCalled()
    })
  })

  // ============ 轮询逻辑 ============

  describe('scan polling', () => {
    it('startScanPolling 每 1.5s 轮询扫描状态', async () => {
      _wsState.degraded = true // 强制轮询模式
      currentMockApi.mocks.scanStart.mockResolvedValue(
        makeScanStatus({ task_id: 'scan-1', status: 'running' }),
      )
      currentMockApi.mocks.scanStatus.mockResolvedValue(makeScanStatus({ scanned: 60 }))

      const store = useDedupStore()
      await store.startScan('all')

      await vi.advanceTimersByTimeAsync(1500)
      expect(currentMockApi.mocks.scanStatus).toHaveBeenCalledWith('scan-1')

      store.stopScanPolling()
    })

    it('订阅后运行中 degraded 会启动扫描轮询 fallback', async () => {
      currentMockApi.mocks.scanStart.mockResolvedValue(
        makeScanStatus({ task_id: 'scan-1', status: 'running' }),
      )
      currentMockApi.mocks.scanStatus.mockResolvedValue(makeScanStatus({ scanned: 60 }))

      const store = useDedupStore()
      await store.startScan('all')

      expect(_wsSubscriptions.has('dedup.scan.scan-1')).toBe(true)
      _wsState.degraded = true
      _wsDegradedHandlers.forEach((handler) => handler(true))

      await vi.advanceTimersByTimeAsync(1500)
      expect(currentMockApi.mocks.scanStatus).toHaveBeenCalledWith('scan-1')

      store.stopScanPolling()
    })

    it('WebSocket 连接但扫描事件静默时仍用轮询刷新已扫数字', async () => {
      currentMockApi.mocks.scanStart.mockResolvedValue(
        makeScanStatus({ task_id: 'scan-1', status: 'running', scanned: 23_600 }),
      )
      currentMockApi.mocks.scanStatus.mockResolvedValue(makeScanStatus({ scanned: 24_000 }))

      const store = useDedupStore()
      await store.startScan('all')

      expect(_wsState.degraded).toBe(false)
      expect(_wsSubscriptions.has('dedup.scan.scan-1')).toBe(true)

      await vi.advanceTimersByTimeAsync(1500)

      expect(currentMockApi.mocks.scanStatus).toHaveBeenCalledWith('scan-1')
      expect(store.scan.scanned).toBe(24_000)

      store.stopScanPolling()
    })

    it('扫描完成后自动停止轮询', async () => {
      currentMockApi.mocks.scanStart.mockResolvedValue(
        makeScanStatus({ task_id: 'scan-1', status: 'running' }),
      )

      const store = useDedupStore()
      await store.startScan('all')

      // 轮询返回终态
      currentMockApi.mocks.scanStatus.mockResolvedValue(makeScanStatus({ status: 'completed' }))
      await vi.advanceTimersByTimeAsync(1500)

      // 再推进不应再调用
      currentMockApi.mocks.scanStatus.mockClear()
      await vi.advanceTimersByTimeAsync(3000)
      expect(currentMockApi.mocks.scanStatus).not.toHaveBeenCalled()
    })

    it('轮询先拿到完成状态时也刷新重复组列表（WS 的 completed 事件可能永远不来）', async () => {
      currentMockApi.mocks.scanStart.mockResolvedValue(
        makeScanStatus({ task_id: 'scan-1', status: 'running' }),
      )
      currentMockApi.mocks.groupsList.mockResolvedValue({
        items: [makeGroupItem({ group_id: 'g-new' })],
        total: 1,
        page: 1,
        page_size: 50,
        task_id: 'scan-1',
      })
      const store = useDedupStore()
      await store.startScan('all')
      currentMockApi.mocks.groupsList.mockClear()

      currentMockApi.mocks.scanStatus.mockResolvedValue(
        makeScanStatus({ task_id: 'scan-1', status: 'completed' }),
      )
      await vi.advanceTimersByTimeAsync(1500)

      expect(currentMockApi.mocks.groupsList).toHaveBeenCalledTimes(1)
      expect(currentMockApi.mocks.groupsList).toHaveBeenCalledWith(
        expect.objectContaining({ task_id: 'scan-1' }),
      )

      // 之后同一个终态再来一次（WS 迟到或下一次校准），不重复刷新
      _wsSubscriptions.get('dedup.scan.scan-1')?.({
        channel: 'dedup.scan.scan-1',
        type: 'scan.updated',
        data: { task: { task_id: 'scan-1', status: 'completed' } },
        ts: Date.now(),
      })
      expect(currentMockApi.mocks.groupsList).toHaveBeenCalledTimes(1)
    })

    it('stopScanPolling 清除定时器', async () => {
      currentMockApi.mocks.scanStart.mockResolvedValue(
        makeScanStatus({ task_id: 'scan-1', status: 'running' }),
      )

      const store = useDedupStore()
      await store.startScan('all')

      store.stopScanPolling()

      currentMockApi.mocks.scanStatus.mockClear()
      await vi.advanceTimersByTimeAsync(3000)
      expect(currentMockApi.mocks.scanStatus).not.toHaveBeenCalled()
    })

    it('轮询中 API 错误不中断后续轮询', async () => {
      _wsState.degraded = true // 强制轮询模式
      currentMockApi.mocks.scanStart.mockResolvedValue(
        makeScanStatus({ task_id: 'scan-1', status: 'running' }),
      )

      const store = useDedupStore()
      await store.startScan('all')

      // 第一次轮询失败
      currentMockApi.mocks.scanStatus.mockRejectedValueOnce(new Error('timeout'))
      await vi.advanceTimersByTimeAsync(1500)

      // 第二次轮询成功
      currentMockApi.mocks.scanStatus.mockResolvedValue(makeScanStatus({ scanned: 70 }))
      await vi.advanceTimersByTimeAsync(1500)
      expect(currentMockApi.mocks.scanStatus).toHaveBeenCalledTimes(2)

      store.stopScanPolling()
    })

    it('轮询中 AbortError 不打印警告（静默忽略）', async () => {
      currentMockApi.mocks.scanStart.mockResolvedValue(
        makeScanStatus({ task_id: 'scan-1', status: 'running' }),
      )

      const store = useDedupStore()
      await store.startScan('all')

      const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {})
      currentMockApi.mocks.scanStatus.mockRejectedValueOnce(new AbortError('cancelled'))
      await vi.advanceTimersByTimeAsync(1500)

      expect(warnSpy).not.toHaveBeenCalled()
      warnSpy.mockRestore()
      store.stopScanPolling()
    })
  })

  // ============ openGroup / closeDrawer ============

  describe('openGroup / closeDrawer', () => {
    it('openGroup 设置抽屉状态并加载详情', async () => {
      const detail = makeGroupDetail()
      currentMockApi.mocks.groupsDetail.mockResolvedValue(detail)

      const store = useDedupStore()
      await store.openGroup('g1')

      expect(store.drawer.open).toBe(true)
      expect(store.drawer.groupId).toBe('g1')
      expect(store.drawer.detail).toEqual(detail)
      expect(store.drawer.loading).toBe(false)
      expect(store.drawer.error).toBeNull()
      expect(store.drawer.selected.size).toBe(0)
    })

    it('openGroup 加载失败设置 drawer.error', async () => {
      currentMockApi.mocks.groupsDetail.mockRejectedValue(new Error('not found'))

      const store = useDedupStore()
      await store.openGroup('g1')

      expect(store.drawer.error).toBe('not found')
      expect(store.drawer.loading).toBe(false)
    })

    it('openGroup AbortError 不设置 error', async () => {
      currentMockApi.mocks.groupsDetail.mockRejectedValue(new AbortError())

      const store = useDedupStore()
      await store.openGroup('g1')

      expect(store.drawer.error).toBeNull()
    })

    it('closeDrawer 关闭抽屉', async () => {
      currentMockApi.mocks.groupsDetail.mockResolvedValue(makeGroupDetail())

      const store = useDedupStore()
      await store.openGroup('g1')
      store.closeDrawer()

      expect(store.drawer.open).toBe(false)
    })

    it('toggleSelect 切换文件选中状态', async () => {
      currentMockApi.mocks.groupsDetail.mockResolvedValue(makeGroupDetail())

      const store = useDedupStore()
      await store.openGroup('g1')

      store.toggleSelect('f1')
      expect(store.drawer.selected.has('f1')).toBe(true)

      store.toggleSelect('f1')
      expect(store.drawer.selected.has('f1')).toBe(false)
    })
  })

  // ============ cleanSelected ============

  describe('cleanSelected', () => {
    it('无选中文件时返回失败', async () => {
      const store = useDedupStore()
      const result = await store.cleanSelected()

      expect(result.ok).toBe(false)
      expect(result.detail).toBe('没有选中文件')
    })

    it('清理成功：清空选中、刷新详情和列表', async () => {
      currentMockApi.mocks.groupsDetail.mockResolvedValue(makeGroupDetail())
      currentMockApi.mocks.cleanPreview.mockResolvedValue({ plan_id: 'plan-1' })
      currentMockApi.mocks.cleanExecute.mockResolvedValue({
        plan_id: 'plan-1',
        status: 'completed',
        success_count: 1,
        failed_count: 0,
      })
      currentMockApi.mocks.groupsList.mockResolvedValue({
        items: [],
        total: 0,
        page: 1,
        page_size: 50,
      })

      const store = useDedupStore()
      await store.openGroup('g1')
      store.toggleSelect('f2')

      const result = await store.cleanSelected()

      expect(result.ok).toBe(true)
      expect(store.drawer.selected.size).toBe(0)
      expect(currentMockApi.mocks.cleanPreview).toHaveBeenCalledWith({
        file_ids: ['f2'],
        action: 'trash',
        local_action: 'quarantine',
      })
      expect(currentMockApi.mocks.cleanExecute).toHaveBeenCalledWith({ plan_id: 'plan-1' })
      // openGroup 和 loadGroups 被再次调用
      expect(currentMockApi.mocks.groupsDetail).toHaveBeenCalledTimes(2)
      expect(currentMockApi.mocks.groupsList).toHaveBeenCalled()
    })

    it('清理失败：返回错误信息', async () => {
      currentMockApi.mocks.groupsDetail.mockResolvedValue(makeGroupDetail())
      currentMockApi.mocks.cleanPreview.mockRejectedValue(new Error('清理失败'))

      const store = useDedupStore()
      await store.openGroup('g1')
      store.toggleSelect('f1')

      const result = await store.cleanSelected()

      expect(result.ok).toBe(false)
      expect(result.detail).toBe('清理失败')
    })

    it('计划包含阻塞项时不执行并提示未清理文件', async () => {
      currentMockApi.mocks.groupsDetail.mockResolvedValue(makeGroupDetail())
      currentMockApi.mocks.cleanPreview.mockResolvedValue({
        plan_id: 'blocked-plan',
        summary: { executable_items: 0, blocked_items: 1 },
      })

      const store = useDedupStore()
      await store.openGroup('g1')
      store.toggleSelect('f1')

      const result = await store.cleanSelected()

      expect(result.ok).toBe(false)
      expect(result.detail).toBe('1 个文件无法清理，请刷新扫描结果')
      expect(currentMockApi.mocks.cleanExecute).not.toHaveBeenCalled()
    })
  })

  // ============ dispose ============

  describe('dispose', () => {
    it('停止轮询并取消 onRefresh 监听', async () => {
      const offFn = vi.fn()
      mockOnRefresh.mockReturnValue(offFn)

      currentMockApi.mocks.scanStart.mockResolvedValue(
        makeScanStatus({ task_id: 'scan-1', status: 'running' }),
      )

      const store = useDedupStore()
      await store.startScan('all')

      store.dispose()

      expect(offFn).toHaveBeenCalled()

      // 轮询已停止
      currentMockApi.mocks.scanStatus.mockClear()
      await vi.advanceTimersByTimeAsync(3000)
      expect(currentMockApi.mocks.scanStatus).not.toHaveBeenCalled()
    })
  })

  // ============ onRefresh 集成 ============

  describe('onRefresh integration', () => {
    it('注册 onRefresh 回调', () => {
      useDedupStore()
      expect(mockOnRefresh).toHaveBeenCalledWith(expect.any(Function))
    })
  })
})
