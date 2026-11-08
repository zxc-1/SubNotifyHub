// Dedup store 单元测试
// Mock 策略：vi.mock useDedupApi / useAppStore / useWebSocket，隔离 API 与全局状态

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { AbortError, ApiError } from '@/api/errors'
import type { DedupApi, GroupListItem, GroupDetail, MonitorLog, ScanStatus } from '@/features/dedup/api'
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
    groupsMedia: vi.fn().mockResolvedValue({}),
    historyList: vi.fn().mockResolvedValue([]),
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
      media: mocks.groupsMedia,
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
    history: {
      list: mocks.historyList,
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

    it('统计行取全量快照 snapshot_summary，而不是当前页求和', async () => {
      // 回归：之前文件数 / 可释空间是当前页 items 求和，翻页、筛选都会让顶部数字跳动且偏小。
      const items = [
        makeGroupItem({ file_count: 3, reclaimable_size: 1000 }),
        makeGroupItem({ group_id: 'g2', file_count: 5, reclaimable_size: 2000 }),
      ]
      currentMockApi.mocks.groupsList.mockResolvedValue({
        items,
        total: 2,
        page: 1,
        page_size: 50,
        snapshot_summary: { groups: 14, files: 31, reclaimable_size: 249_000, by_media_type: { movie: 9, tv: 5 } },
      })

      const store = useDedupStore()
      await store.loadGroups()

      expect(store.kpi).toMatchObject({ groups: 14, files: 31, reclaimable: 249_000, byMediaType: { movie: 9, tv: 5 } })
    })

    it('没有快照统计时文件数 / 可释空间为未知（null），不退回当前页求和', async () => {
      currentMockApi.mocks.groupsList.mockResolvedValue({
        items: [makeGroupItem({ file_count: 3, reclaimable_size: 1000 })],
        total: 7,
        page: 1,
        page_size: 50,
      })

      const store = useDedupStore()
      await store.loadGroups()

      expect(store.kpi).toMatchObject({ groups: 7, files: null, reclaimable: null })
    })

    it('列表加载后按反查键批量反查片名 / 海报，同一键只查一次，空键不查', async () => {
      currentMockApi.mocks.groupsList.mockResolvedValue({
        items: [
          makeGroupItem({ group_id: 'a', media_id: 'tmdb:1', media_lookup_id: 'tmdb:1' }),
          makeGroupItem({ group_id: 'b', media_id: 'tmdb:1', media_lookup_id: 'tmdb:1' }),
          makeGroupItem({ group_id: 'c', media_id: 'tmdb:2|S01E03', media_lookup_id: 'tmdb:2|S01E03' }),
          makeGroupItem({ group_id: 'd', media_id: '', media_lookup_id: null }),
          // 集号写成「第01集」的剧集：media_id 是裸 id，反查键带 |tv（不能按 media_id 查，会命中同号电影）
          makeGroupItem({ group_id: 'e', media_id: 'tmdb:94029', media_lookup_id: 'tmdb:94029|tv' }),
        ],
        total: 5,
        page: 1,
        page_size: 50,
      })
      const info = { matched: true, kind: 'movie', title: '沙丘2', year: 2024, rating: 8.1, poster_url: '/p', backdrop_url: '/b' }
      currentMockApi.mocks.groupsMedia.mockResolvedValue({ 'tmdb:1': info })

      const store = useDedupStore()
      await store.loadGroups()
      await vi.waitFor(() => expect(store.media['tmdb:1']).toEqual(info))
      await store.loadGroups()

      expect(currentMockApi.mocks.groupsMedia).toHaveBeenCalledTimes(1)
      expect(currentMockApi.mocks.groupsMedia).toHaveBeenCalledWith(['tmdb:1', 'tmdb:2|S01E03', 'tmdb:94029|tv'])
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

  // 统计行「上次扫描 · 范围」：只取与当前快照同一 task_id 的扫描记录，对不上就不显示，不拿别的扫描充数
  describe('snapshotScan', () => {
    const entry = (taskId: string, target = 'emby') => ({ task_id: taskId, scan_time: '2026-10-26T08:00:00Z', status: 'completed', options: { target } })

    it('列表快照对应的扫描记录 → 扫描时间与范围', async () => {
      currentMockApi.mocks.groupsList.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 24, task_id: 'scan-1' })
      currentMockApi.mocks.historyList.mockResolvedValue([entry('scan-2', 'all'), entry('scan-1', '115')])
      const store = useDedupStore()

      await store.loadGroups()
      await vi.waitFor(() => expect(store.snapshotScan).not.toBeNull())

      expect(currentMockApi.mocks.historyList).toHaveBeenCalledWith({ status: 'completed', page_size: 10 })
      expect(store.snapshotScan).toEqual({ at: '2026-10-26T08:00:00Z', target: '115' })
    })

    it('找不到同一快照的记录或请求失败：不显示，不拿别的扫描顶替', async () => {
      currentMockApi.mocks.groupsList.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 24, task_id: 'scan-1' })
      currentMockApi.mocks.historyList.mockResolvedValue([entry('scan-9')])
      const store = useDedupStore()
      await store.loadGroups()
      await vi.waitFor(() => expect(currentMockApi.mocks.historyList).toHaveBeenCalled())
      expect(store.snapshotScan).toBeNull()

      currentMockApi.mocks.historyList.mockRejectedValue(new Error('history down'))
      await store.loadGroups()
      await vi.waitFor(() => expect(currentMockApi.mocks.historyList).toHaveBeenCalledTimes(2))
      expect(store.snapshotScan).toBeNull()
      expect(store.groups.error).toBeNull()
    })

    it('同一快照翻页 / 改筛选不重复查；查到之前（记录还没写入）下次加载会重试', async () => {
      currentMockApi.mocks.groupsList.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 24, task_id: 'scan-1' })
      currentMockApi.mocks.historyList.mockResolvedValueOnce([]).mockResolvedValue([entry('scan-1')])
      const store = useDedupStore()

      await store.loadGroups()
      await vi.waitFor(() => expect(currentMockApi.mocks.historyList).toHaveBeenCalledTimes(1))
      await store.loadGroups()
      await vi.waitFor(() => expect(store.snapshotScan).not.toBeNull())
      await store.loadGroups()

      expect(currentMockApi.mocks.historyList).toHaveBeenCalledTimes(2)
    })
  })

  // 入库监控三份数据：24 小时（统计 + 分布）、待确认（全部时间）、处理记录（所选范围，不含待确认）
  describe('monitor logs', () => {
    const DONE = ['detected', 'merged', 'kept_new', 'kept_existing', 'ignored']
    const log = (id: string, extra: Partial<MonitorLog> = {}): MonitorLog => ({ log_id: id, timestamp: '2026-10-27T08:00:00+00:00', result: 'pending', ...extra })
    const page = (ids: string[], total = ids.length, extra: Partial<MonitorLog> = {}) => ({ items: ids.map((id) => log(id, extra)), total })
    const deferred = <T,>() => {
      let resolve!: (v: T) => void
      const promise = new Promise<T>((r) => (resolve = r))
      return { promise, resolve }
    }
    type LogsParams = { range?: string; result?: string[]; limit?: number }
    function routeLogs(by: { day?: ReturnType<typeof page>; pending?: ReturnType<typeof page>; history?: ReturnType<typeof page> }) {
      currentMockApi.mocks.monitorLogs.mockImplementation(async (p: LogsParams) => {
        if (p.result?.length === 1 && p.result[0] === 'pending') return by.pending ?? page([])
        if (p.range === '24h' && !p.result) return by.day ?? page([])
        return by.history ?? page([])
      })
    }

    it('一次刷新发三个请求：24 小时全部、待确认（不限时间）、处理记录（默认 30 天、不含待确认），都带 limit=200', async () => {
      routeLogs({ day: page(['d1', 'd2'], 7), pending: page(['p1'], 3), history: page(['h1'], 12) })
      const store = useDedupStore()

      await store.loadMonitorLogs()

      const calls = currentMockApi.mocks.monitorLogs.mock.calls.map((c) => c[0])
      expect(calls).toHaveLength(3)
      expect(calls).toEqual(
        expect.arrayContaining([
          { range: '24h', limit: 200 },
          { result: ['pending'], limit: 200 },
          { range: '30d', result: DONE, limit: 200 },
        ]),
      )
      expect(store.monitor.day).toEqual({ items: [log('d1'), log('d2')], total: 7 })
      expect(store.monitor.pending.total).toBe(3)
      expect(store.monitor.history.total).toBe(12)
      expect(store.monitor.loaded).toBe(true)
      expect(store.monitor.error).toBeNull()
    })

    it('切换处理记录的时间范围只重拉处理记录，24 小时统计与待确认不动', async () => {
      routeLogs({ day: page(['d1']), pending: page(['p1']), history: page(['h1']) })
      const store = useDedupStore()
      await store.loadMonitorLogs()
      currentMockApi.mocks.monitorLogs.mockClear()

      store.setMonitorRange('7d')
      await vi.waitFor(() => expect(store.monitor.historyLoading).toBe(false))

      expect(currentMockApi.mocks.monitorLogs).toHaveBeenCalledTimes(1)
      expect(currentMockApi.mocks.monitorLogs).toHaveBeenCalledWith({ range: '7d', result: DONE, limit: 200 })
      expect(store.monitor.range).toBe('7d')
      expect(store.monitor.day.items.map((l) => l.log_id)).toEqual(['d1'])
      expect(store.monitor.pending.items.map((l) => l.log_id)).toEqual(['p1'])
    })

    it('快速连切范围：先发的慢请求后返回，不能覆盖后选范围的结果', async () => {
      const slow = deferred<ReturnType<typeof page>>()
      currentMockApi.mocks.monitorLogs.mockImplementationOnce(() => slow.promise).mockImplementationOnce(async () => page(['h-30d']))
      const store = useDedupStore()

      store.setMonitorRange('7d')
      store.setMonitorRange('30d')
      await vi.waitFor(() => expect(store.monitor.history.items.map((l) => l.log_id)).toEqual(['h-30d']))
      slow.resolve(page(['h-7d']))
      await slow.promise
      await Promise.resolve()

      expect(store.monitor.range).toBe('30d')
      expect(store.monitor.history.items.map((l) => l.log_id)).toEqual(['h-30d'])
    })

    it('处理一条记录后三份数据一起刷新：待确认少一条、处理记录多一条、统计跟着变', async () => {
      routeLogs({ day: page(['p1']), pending: page(['p1']), history: page([]) })
      const store = useDedupStore()
      await store.loadMonitorLogs()
      vi.mocked(currentMockApi.api.monitor.keepNew).mockResolvedValue({ ok: true })
      routeLogs({ day: page(['p1'], 1, { result: 'kept_new', decided_by: 'manual' }), pending: page([]), history: page(['p1'], 1, { result: 'kept_new' }) })
      currentMockApi.mocks.monitorLogs.mockClear()

      const r = await store.applyMonitorAction('p1', 'keep_new')

      expect(r).toEqual({ ok: true })
      expect(currentMockApi.api.monitor.keepNew).toHaveBeenCalledWith('p1')
      expect(currentMockApi.mocks.monitorLogs).toHaveBeenCalledTimes(3)
      expect(store.monitor.pending).toEqual({ items: [], total: 0 })
      expect(store.monitor.history.items.map((l) => l.result)).toEqual(['kept_new'])
    })

    it('监控设置读取失败的提示不会被随后成功的日志加载清掉；重试成功后才消失', async () => {
      routeLogs({})
      currentMockApi.mocks.monitorConfig.mockRejectedValueOnce(new Error('配置读取失败'))
      const store = useDedupStore()

      await store.loadMonitorConfig()
      await store.loadMonitorLogs()
      expect(store.monitor.configError).toBe('配置读取失败')
      expect(store.monitor.error).toBeNull()

      currentMockApi.mocks.monitorConfig.mockResolvedValueOnce({ enabled: true, strategy: 'pending', score_threshold: 0.8 })
      await store.loadMonitorConfig()
      expect(store.monitor.configError).toBeNull()
      expect(store.monitor.config?.strategy).toBe('pending')
    })

    it('待确认与处理记录按反查键批量反查片名 / 海报：去重、跳过空键、已查过的不再查；只进分布图的记录不查', async () => {
      routeLogs({
        day: page(['d9'], 1, { media_lookup_id: 'tmdb:9' }),
        pending: { items: [log('p1', { media_lookup_id: 'tmdb:1' }), log('p2', { media_lookup_id: 'tmdb:1' }), log('p3', { media_lookup_id: null })], total: 3 },
        history: { items: [log('h1', { media_lookup_id: 'tmdb:2|S01E03', result: 'merged' })], total: 1 },
      })
      const info = { matched: true, kind: 'movie', title: '沙丘2', year: 2024, rating: 8.1, poster_url: '/p', backdrop_url: '/b' }
      currentMockApi.mocks.groupsMedia.mockResolvedValue({ 'tmdb:1': info })
      const store = useDedupStore()

      await store.loadMonitorLogs()
      await vi.waitFor(() => expect(store.media['tmdb:1']).toEqual(info))
      await store.loadMonitorLogs()

      expect(currentMockApi.mocks.groupsMedia).toHaveBeenCalledTimes(1)
      expect(currentMockApi.mocks.groupsMedia).toHaveBeenCalledWith(['tmdb:1', 'tmdb:2|S01E03'])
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
      // 默认选中非保留版本（f1 recommend=keep 是保留项）
      expect([...store.drawer.selected]).toEqual(['f2'])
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

  // 清理分两步：抽屉里选文件 → 预览（逐文件列出后端给的动作）→ 执行。
  // 预览里不可执行的文件如实列出并跳过，其余照常执行（用户已确认的语义；后端执行器本就逐项跳过 allowed=false）。
  describe('清理：预览 → 执行', () => {
    const DETAIL = {
      group_id: 'g1',
      file_count: 3,
      total_size: 3_000_000,
      reclaimable_size: 2_000_000,
      recommended_file_id: 'keep',
      files: [
        { file_id: 'keep', path: '/a/keep.mkv', size: 1_000_000, is_recommended: true },
        { file_id: 'drop-115', path: '/b/drop.mkv', size: 1_000_000, data_source: '115' },
        { file_id: 'drop-local', path: '/c/drop.mkv', size: 1_000_000, data_source: 'emby' },
      ],
    }
    const PLAN = {
      plan_id: 'plan-1',
      items: [
        { file_id: 'drop-115', allowed: true, status: 'planned', remote_action: 'trash', local_action: 'none' },
        { file_id: 'drop-local', allowed: false, status: 'blocked', remote_action: 'none', local_action: 'none' },
      ],
      summary: { executable_items: 1, blocked_items: 1 },
    }

    async function openedStore() {
      currentMockApi.mocks.groupsDetail.mockResolvedValue(DETAIL)
      currentMockApi.mocks.groupsList.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50, task_id: 'scan-1' })
      const store = useDedupStore()
      await store.loadGroups()
      await store.openGroup('g1')
      return store
    }

    it('打开组详情时默认选中所有非保留版本', async () => {
      const store = await openedStore()

      expect([...store.drawer.selected].sort()).toEqual(['drop-115', 'drop-local'])
      expect(store.drawer.step).toBe('detail')
    })

    it('预览：按选中文件请求清理计划，进入预览步骤，不执行', async () => {
      currentMockApi.mocks.cleanPreview.mockResolvedValue(PLAN)
      const store = await openedStore()

      await store.previewClean()

      expect(currentMockApi.mocks.cleanPreview).toHaveBeenCalledWith({
        file_ids: ['drop-115', 'drop-local'],
        action: 'trash',
        local_action: 'quarantine',
        task_id: 'scan-1',
      })
      expect(store.drawer.step).toBe('preview')
      expect(store.drawer.plan?.plan_id).toBe('plan-1')
      expect(currentMockApi.mocks.cleanExecute).not.toHaveBeenCalled()
    })

    it('没有选中文件时不请求预览', async () => {
      const store = await openedStore()
      store.toggleSelect('drop-115')
      store.toggleSelect('drop-local')

      await store.previewClean()

      expect(currentMockApi.mocks.cleanPreview).not.toHaveBeenCalled()
      expect(store.drawer.step).toBe('detail')
    })

    it('执行：含不可清理文件时仍执行其余文件，返回成功 / 跳过 / 失败计数并刷新', async () => {
      currentMockApi.mocks.cleanPreview.mockResolvedValue(PLAN)
      currentMockApi.mocks.cleanExecute.mockResolvedValue({ plan_id: 'plan-1', status: 'completed', success_count: 1, failed_count: 0 })
      const store = await openedStore()
      await store.previewClean()
      currentMockApi.mocks.groupsDetail.mockClear()

      const result = await store.executeCleanPlan()

      expect(currentMockApi.mocks.cleanExecute).toHaveBeenCalledWith({ plan_id: 'plan-1' })
      expect(result).toEqual({ ok: true, cleaned: 1, skipped: 1, failed: 0, groupRemoved: false })
      expect(currentMockApi.mocks.groupsDetail).toHaveBeenCalledTimes(1)
      expect(store.drawer.step).toBe('detail')
      expect(store.drawer.open).toBe(true)
    })

    it('执行后组只剩一个版本被后端删除：关闭抽屉并告知组已消失，而不是显示加载失败', async () => {
      currentMockApi.mocks.cleanPreview.mockResolvedValue(PLAN)
      currentMockApi.mocks.cleanExecute.mockResolvedValue({ plan_id: 'plan-1', status: 'completed', success_count: 1, failed_count: 0 })
      const store = await openedStore()
      await store.previewClean()
      currentMockApi.mocks.groupsDetail.mockRejectedValue(new ApiError('重复组 g1 不存在', 404, 'dedup.groups.not_found'))

      const result = await store.executeCleanPlan()

      expect(result).toEqual({ ok: true, cleaned: 1, skipped: 1, failed: 0, groupRemoved: true })
      expect(store.drawer.open).toBe(false)
      expect(store.drawer.error).toBeNull()
    })

    it('计划里没有可执行项时不调用执行接口', async () => {
      currentMockApi.mocks.cleanPreview.mockResolvedValue({ plan_id: 'p0', items: [PLAN.items[1]], summary: { executable_items: 0, blocked_items: 1 } })
      const store = await openedStore()
      await store.previewClean()

      const result = await store.executeCleanPlan()

      expect(result).toEqual({ ok: false, cleaned: 0, skipped: 1, failed: 0, groupRemoved: false, detail: '没有可清理的文件' })
      expect(currentMockApi.mocks.cleanExecute).not.toHaveBeenCalled()
    })

    it('执行有失败项时 ok=false 并带回失败数', async () => {
      currentMockApi.mocks.cleanPreview.mockResolvedValue(PLAN)
      currentMockApi.mocks.cleanExecute.mockResolvedValue({ plan_id: 'plan-1', status: 'remote_failed', success_count: 0, failed_count: 1 })
      const store = await openedStore()
      await store.previewClean()

      const result = await store.executeCleanPlan()

      expect(result).toMatchObject({ ok: false, cleaned: 0, failed: 1 })
    })
  })

  // 抽屉内改保留版本 / 清理后的静默刷新：不闪「加载中」，保留用户的勾选意图
  describe('refreshDrawer', () => {
    const files = [
      { file_id: 'a', path: '/m/a.mkv', size: 3, is_recommended: true },
      { file_id: 'b', path: '/m/b.mkv', size: 2 },
      { file_id: 'c', path: '/m/c.mkv', size: 1 },
    ]
    const detailWithKeep = (keep: string) => ({
      group_id: 'g1',
      file_count: 3,
      total_size: 6,
      reclaimable_size: 6 - files.find((f) => f.file_id === keep)!.size,
      recommended_file_id: keep,
      files: files.map((f) => ({ ...f, is_recommended: f.file_id === keep })),
    })

    async function openedWithKeep(keep: string) {
      currentMockApi.mocks.groupsDetail.mockResolvedValue(detailWithKeep(keep))
      currentMockApi.mocks.groupsList.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 24, task_id: 'scan-1' })
      const store = useDedupStore()
      await store.loadGroups()
      await store.openGroup('g1')
      return store
    }

    it('换了保留版本：新保留项移出清理、旧保留项加入清理，用户手动取消的仍不勾', async () => {
      const store = await openedWithKeep('a')
      store.toggleSelect('b')
      expect([...store.drawer.selected].sort()).toEqual(['c'])
      currentMockApi.mocks.groupsDetail.mockResolvedValue(detailWithKeep('c'))

      const pending = store.refreshDrawer()
      expect(store.drawer.loading).toBe(false)
      expect(store.drawer.detail?.recommended_file_id).toBe('a')
      const status = await pending

      expect(status).toBe('ok')
      expect(store.drawer.detail?.recommended_file_id).toBe('c')
      expect([...store.drawer.selected].sort()).toEqual(['a'])
      expect(currentMockApi.mocks.groupsDetail).toHaveBeenLastCalledWith('g1', 'scan-1')
    })

    it('组已被后端删除（404）：关闭抽屉，返回 gone', async () => {
      const store = await openedWithKeep('a')
      currentMockApi.mocks.groupsDetail.mockRejectedValue(new ApiError('重复组 g1 不存在', 404, 'dedup.groups.not_found'))

      await expect(store.refreshDrawer()).resolves.toBe('gone')
      expect(store.drawer.open).toBe(false)
      expect(store.drawer.error).toBeNull()
    })

    it('其他刷新失败：保留原内容并提示错误，不关闭抽屉', async () => {
      const store = await openedWithKeep('a')
      currentMockApi.mocks.groupsDetail.mockRejectedValue(new Error('网络异常'))

      await expect(store.refreshDrawer()).resolves.toBe('failed')
      expect(store.drawer.open).toBe(true)
      expect(store.drawer.detail?.recommended_file_id).toBe('a')
      expect(store.drawer.error).toBe('网络异常')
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
