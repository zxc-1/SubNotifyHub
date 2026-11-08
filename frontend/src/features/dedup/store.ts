// features/dedup/store.ts —— Dedup 全局状态
// 分区：scan / groups / drawer / monitor / settings(templates) / kpi。

import { defineStore } from 'pinia'
import { ref, reactive, computed } from 'vue'
import { useAppStore } from '@/stores/app'
import { useWebSocket, type WSEvent } from '@/composables/useWebSocket'
import { AbortError, ApiError } from '@/api/errors'
import {
  useDedupApi,
  type CleanPlan,
  type DedupMediaInfo,
  type GroupListItem,
  type GroupDetail,
  type MonitorConfig,
  type MonitorLog,
  type MonitorLogRange,
  type MonitorLogResult,
  type ScanStartInput,
  type ScanStatus,
  type ScanTarget,
  type TemplateItem,
} from './api'
import { isTerminalScan } from './utils'
import { isRecommendedFile, mediaKeyOf } from './groupView'

interface ScanState {
  status: ScanStatus['status']
  target: ScanTarget
  options: Required<Pick<ScanStartInput, 'video_only' | 'recursive'>> & {
    path_filter: string
    scope_cid: string | null
    emby_library: string | null
  }
  total: number
  scanned: number
  found_groups: number
  current_path: string
  started_at: number
  task_id: string | null
}

interface GroupsState {
  items: GroupListItem[]
  task_id: string | null
  page: number
  page_size: number
  total: number
  sort: string
  filters: {
    media_type: '' | 'movie' | 'series' | 'adult'
    match_type: '' | 'exact' | 'media_id' | 'similarity'
    path_filter: string
  }
  density: 'card' | 'compact'
  loading: boolean
  error: string | null
}

interface DrawerState {
  open: boolean
  groupId: string | null
  detail: GroupDetail | null
  /** 要清理的文件；打开详情时默认 = 所有非保留版本 */
  selected: Set<string>
  loading: boolean
  error: string | null
  /** detail：版本对比与选择；preview：逐文件列出清理计划，确认前不改动任何文件 */
  step: 'detail' | 'preview'
  plan: CleanPlan | null
  planBusy: boolean
  planError: string | null
}

export interface CleanOutcome {
  ok: boolean
  cleaned: number
  skipped: number
  failed: number
  /** 清理后组里只剩一个版本，后端已删除该组（抽屉随之关闭） */
  groupRemoved: boolean
  detail?: string
}

/** 静默刷新抽屉的结果：gone = 组已被后端删除（只剩一个版本） */
export type DrawerRefresh = 'ok' | 'gone' | 'failed'

/** 当前列表快照对应的那次扫描：扫描时间（ISO）与范围（all / 115 / emby） */
export interface SnapshotScan {
  at: string
  target: string
}

interface LogSlice {
  items: MonitorLog[]
  /** 截断前的条数（后端 total_count） */
  total: number
}

// 入库监控三份数据各取各的：24 小时（统计 + 分布图）、待确认（全部时间）、处理记录（所选范围，不含待确认）
interface MonitorState {
  config: MonitorConfig | null
  /** 读取监控设置失败；与日志加载错误分开，日志加载成功不会把它清掉 */
  configError: string | null
  day: LogSlice
  pending: LogSlice
  history: LogSlice
  range: MonitorLogRange
  /** 三份数据至少加载过一次（不论成败）；之后刷新不再显示整页加载态 */
  loaded: boolean
  loading: boolean
  historyLoading: boolean
  /** 三份数据里当前仍失败的那份的错误 */
  error: string | null
}

interface SettingsState {
  templates: TemplateItem[]
  active_template: string | null
}

// 顶部统计行：来自后端全量快照统计（与筛选 / 分页无关）；拿不到时为 null，界面显示「—」，不拿当前页求和冒充
interface KpiState {
  groups: number
  files: number | null
  reclaimable: number | null
  byMediaType: Record<string, number>
  last_scan_at: number
}

function isAbort(err: unknown): boolean {
  return err instanceof AbortError
}
function describeError(err: unknown): string {
  if (err instanceof Error) return err.message
  return String(err)
}

// 入库监控日志单次最多取多少条（后端上限 200）
const MONITOR_LOG_LIMIT = 200
// 处理记录 = 除待确认以外的全部结果
const MONITOR_DONE_RESULTS: MonitorLogResult[] = ['detected', 'merged', 'kept_new', 'kept_existing', 'ignored']
type MonitorSliceKey = 'day' | 'pending' | 'history'
const emptySlice = (): LogSlice => ({ items: [], total: 0 })

export const useDedupStore = defineStore('dedup', () => {
  const api = useDedupApi()
  const appStore = useAppStore()
  const ws = useWebSocket()

  // ----- state -----
  const ready = ref(false)
  const scan = reactive<ScanState>({
    status: 'idle',
    target: 'all',
    options: {
      video_only: true,
      recursive: true,
      path_filter: '',
      scope_cid: null,
      emby_library: null,
    },
    total: 0,
    scanned: 0,
    found_groups: 0,
    current_path: '',
    started_at: 0,
    task_id: null,
  })

  const groups = reactive<GroupsState>({
    items: [],
    task_id: null,
    page: 1,
    // 卡片是两列，每页 24 组正好排满；首屏只请求一次（不再按列数对齐后重发）
    page_size: 24,
    total: 0,
    sort: 'reclaimable_size:desc',
    filters: { media_type: '', match_type: '', path_filter: '' },
    density: 'card',
    loading: false,
    error: null,
  })

  const drawer = reactive<DrawerState>({
    open: false,
    groupId: null,
    detail: null,
    selected: new Set(),
    loading: false,
    error: null,
    step: 'detail',
    plan: null,
    planBusy: false,
    planError: null,
  })

  // 反查键 → TMDB 片名 / 年份 / 海报（重复组与监控记录共用；纯展示，未命中或失败时保持缺省，界面用文件名解析兜底）
  const media = ref<Record<string, DedupMediaInfo>>({})
  const _mediaRequested = new Set<string>()

  // 当前列表快照来自哪次扫描（统计行「上次扫描 · 范围」）；对不上就是 null，不拿别的扫描顶替
  const snapshotScan = ref<SnapshotScan | null>(null)
  let _snapshotScanFor: string | null = null

  const monitor = reactive<MonitorState>({
    config: null,
    configError: null,
    day: emptySlice(),
    pending: emptySlice(),
    history: emptySlice(),
    range: '30d',
    loaded: false,
    loading: false,
    historyLoading: false,
    error: null,
  })

  const settings = reactive<SettingsState>({
    templates: [],
    active_template: null,
  })

  const kpi = reactive<KpiState>({ groups: 0, files: null, reclaimable: null, byMediaType: {}, last_scan_at: 0 })

  // ----- scan -----
  let _scanPoll: ReturnType<typeof setInterval> | null = null
  let _wsOff: (() => void) | null = null
  let _wsDegradedOff: (() => void) | null = null

  async function refreshActiveScan(): Promise<void> {
    try {
      const r = await api.scan.active()
      if (r.active && r.status) {
        applyScanStatus(r.status)
        // 切页返回/刷新后 store 常驻但 WS 订阅与轮询已在卸载时清除；
        // 若恢复出的扫描仍是非终态，需重建实时更新，否则进度会永远停在此刻数字。
        if (scan.task_id && !isTerminalScan(r.status) && _scanPoll == null && _wsOff == null) {
          startScanPolling()
        }
      } else if (!r.active) {
        scan.status = scan.status === 'running' ? 'idle' : scan.status
        scan.task_id = null
      }
    } catch (err) {
      if (!isAbort(err)) console.warn('refreshActiveScan failed:', err)
    }
  }

  function applyScanStatus(status: ScanStatus): void {
    const wasCompleted = scan.status === 'completed'
    scan.status = status.status
    scan.task_id = status.task_id ?? scan.task_id
    if (status.total != null) scan.total = status.total
    if (status.scanned != null) scan.scanned = status.scanned
    if (status.found_groups != null) scan.found_groups = status.found_groups
    if (status.current_path) scan.current_path = status.current_path
    if (status.started_at) scan.started_at = status.started_at
    if (isTerminalScan(status)) {
      stopScanPolling()
      kpi.last_scan_at = Date.now()
      // 轮询可能比 WS 先拿到终态；它会取消 WS 订阅，WS 的 completed 分支就不会再触发，所以这里也要刷新。
      if (status.status === 'completed' && !wasCompleted) void loadGroups()
    }
  }

  function _applySseProgress(data: Record<string, unknown>): void {
    scan.status = String(data.status ?? scan.status)
    if (data.task_id) scan.task_id = String(data.task_id)
    if (typeof data.total_count === 'number') scan.total = data.total_count
    if (typeof data.scanned_count === 'number') scan.scanned = data.scanned_count
    if (typeof data.duplicate_groups === 'number') scan.found_groups = data.duplicate_groups
    if (data.current_path) scan.current_path = String(data.current_path)
  }

  function startScanPolling(): void {
    if (!scan.task_id) return
    // WebSocket 实时推送（主）+ HTTP 轮询校准（兜住 WS 已连接但 scan.updated 静默丢失）。
    _startScanRealtime(scan.task_id)
  }

  function _startScanRealtime(taskId: string): void {
    stopScanPolling()
    // 订阅该扫描任务的频道（与后端 dedup_scan_channel(task_id) 对齐）。
    _wsOff = ws.subscribe(`dedup.scan.${taskId}`, _onScanWsEvent)
    _wsDegradedOff = ws.onDegradedChange((degraded) => {
      if (degraded && scan.task_id === taskId && !isTerminalScan(scan as ScanStatus)) {
        _startPollFallback()
      }
    })
    // 即使 WS 连接正常，也保留轻量轮询校准：后端事件总线是 best-effort，
    // /ws 握手成功不代表 dedup.scan.<taskId> 一定持续送达。
    _startPollFallback()
  }

  function _onScanWsEvent(evt: WSEvent): void {
    // 后端 payload 形如 {task: ScanTaskStatus.to_dict()}；type = scan.updated。
    const data = (evt.data?.task ?? null) as Record<string, unknown> | null
    if (data == null) return
    const wasCompleted = scan.status === 'completed'
    _applySseProgress(data)
    const status = String(data.status ?? scan.status)
    scan.status = status
    if (status === 'completed' && wasCompleted) {
      // 轮询已经处理过这个终态并刷新了列表
      stopScanPolling()
    } else if (status === 'completed') {
      stopScanPolling()
      kpi.last_scan_at = Date.now()
      void loadGroups()
    } else if (status === 'failed' || status === 'cancelled') {
      if (status === 'failed') scan.status = 'error'
      stopScanPolling()
    }
  }

  function _stopScanRealtime(): void {
    if (_wsOff != null) {
      _wsOff()
      _wsOff = null
    }
    if (_wsDegradedOff != null) {
      _wsDegradedOff()
      _wsDegradedOff = null
    }
  }

  function _startPollFallback(): void {
    if (_scanPoll != null) return
    _scanPoll = setInterval(async () => {
      if (!scan.task_id) return
      try {
        const s = await api.scan.status(scan.task_id)
        applyScanStatus(s)
      } catch (err) {
        if (!isAbort(err)) console.warn('scan poll failed:', err)
      }
    }, 1500)
  }

  function stopScanPolling(): void {
    _stopScanRealtime()
    if (_scanPoll != null) {
      clearInterval(_scanPoll)
      _scanPoll = null
    }
  }

  async function startScan(target: ScanTarget = scan.target): Promise<void> {
    scan.target = target
    try {
      const s = await api.scan.start({
        target,
        video_only: scan.options.video_only,
        recursive: scan.options.recursive,
        path_filter: scan.options.path_filter || null,
        scope_cid: scan.options.scope_cid,
        emby_library: scan.options.emby_library,
      })
      applyScanStatus(s)
      startScanPolling()
    } catch (err) {
      scan.status = 'error'
      throw err
    }
  }

  async function cancelScan(): Promise<void> {
    if (!scan.task_id) return
    await api.scan.cancel(scan.task_id)
    await refreshActiveScan()
  }
  async function pauseScan(): Promise<void> {
    if (!scan.task_id) return
    await api.scan.pause(scan.task_id)
    await refreshActiveScan()
  }
  async function resumeScan(): Promise<void> {
    if (!scan.task_id) return
    await api.scan.resume(scan.task_id)
    await refreshActiveScan()
  }

  // ----- groups -----
  // 扫描进行中时，运行中的任务还没有索引，按它的 task_id 查只会拿到空列表；
  // 这时继续查当前展示的快照（没有的话交给后端取最近一次就绪的快照）。
  function groupsQueryTaskId(): string | null {
    const running = !!scan.status && scan.status !== 'idle' && !isTerminalScan(scan as ScanStatus)
    return running ? groups.task_id : scan.task_id
  }

  async function loadGroups(): Promise<void> {
    groups.loading = true
    groups.error = null
    const taskId = groupsQueryTaskId()
    try {
      const r = await api.groups.list({
        page: groups.page,
        page_size: groups.page_size,
        sort: groups.sort,
        media_type: groups.filters.media_type || undefined,
        match_type: groups.filters.match_type || undefined,
        path_filter: groups.filters.path_filter || undefined,
        task_id: taskId || undefined,
      })
      groups.items = r.items
      groups.task_id = r.task_id ?? taskId
      groups.total = r.total
      const summary = r.snapshot_summary
      kpi.groups = summary?.groups ?? r.total
      kpi.files = summary?.files ?? null
      kpi.reclaimable = summary?.reclaimable_size ?? null
      kpi.byMediaType = summary?.by_media_type ?? {}
      ready.value = true
      appStore.markSynced()
      void loadMediaKeys(r.items.map(mediaKeyOf))
      void loadSnapshotScan(groups.task_id)
    } catch (err) {
      if (!isAbort(err)) groups.error = describeError(err)
    } finally {
      groups.loading = false
    }
  }

  // 同一快照只查一次；没查到（扫描记录可能晚于结果索引写入）则下次加载列表再试
  async function loadSnapshotScan(taskId: string | null): Promise<void> {
    if (!taskId) {
      snapshotScan.value = null
      _snapshotScanFor = null
      return
    }
    if (_snapshotScanFor === taskId) return
    _snapshotScanFor = taskId
    try {
      const entries = await api.history.list({ status: 'completed', page_size: 10 })
      if (_snapshotScanFor !== taskId) return
      const hit = entries.find((e) => e.task_id === taskId)
      snapshotScan.value = hit ? { at: hit.scan_time, target: String(hit.options?.target ?? 'all') } : null
      if (!hit) _snapshotScanFor = null
    } catch (err) {
      if (_snapshotScanFor === taskId) _snapshotScanFor = null
      snapshotScan.value = null
      if (!isAbort(err)) console.warn('读取扫描记录失败，统计行不显示上次扫描：', describeError(err))
    }
  }

  // 按反查键批量反查 TMDB（每批 ≤50，后端上限）。纯展示：失败时这些键退出「已请求」，下次加载再试。
  const MEDIA_BATCH = 50
  async function loadMediaKeys(keys: string[]): Promise<void> {
    const ids = [...new Set(keys)].filter((id) => id && !_mediaRequested.has(id))
    for (let i = 0; i < ids.length; i += MEDIA_BATCH) {
      const batch = ids.slice(i, i + MEDIA_BATCH)
      batch.forEach((id) => _mediaRequested.add(id))
      try {
        const found = await api.groups.media(batch)
        media.value = { ...media.value, ...found }
      } catch (err) {
        batch.forEach((id) => _mediaRequested.delete(id))
        if (!isAbort(err)) console.warn('片名 / 海报反查失败，先用文件名展示：', describeError(err))
      }
    }
  }

  function setGroupsPage(page: number): void {
    groups.page = Math.max(1, page)
    void loadGroups()
  }
  function setGroupsPageSize(pageSize: number): void {
    const normalized = Math.max(1, Math.min(100, Math.floor(pageSize)))
    if (groups.page_size === normalized) return
    groups.page_size = normalized
    groups.page = 1
    void loadGroups()
  }
  function setGroupsSort(sort: string): void {
    groups.sort = sort
    void loadGroups()
  }
  function setGroupsFilter<K extends keyof GroupsState['filters']>(
    key: K,
    value: GroupsState['filters'][K],
  ): void {
    groups.filters[key] = value
    groups.page = 1
    void loadGroups()
  }

  // ----- drawer -----
  // 默认清理 = 除保留版本外的全部；用户可在抽屉里取消勾选想一起留下的版本
  function defaultSelection(detail: GroupDetail | null): Set<string> {
    if (!detail) return new Set()
    const rid = detail.recommended_file_id ?? null
    return new Set((detail.files ?? []).filter((f) => !isRecommendedFile(f, rid)).map((f) => f.file_id))
  }

  async function openGroup(groupId: string): Promise<void> {
    drawer.open = true
    drawer.groupId = groupId
    drawer.detail = null
    drawer.selected = new Set()
    drawer.loading = true
    drawer.error = null
    drawer.step = 'detail'
    drawer.plan = null
    drawer.planError = null
    try {
      drawer.detail = await api.groups.detail(groupId, groups.task_id || scan.task_id)
      drawer.selected = defaultSelection(drawer.detail)
    } catch (err) {
      if (!isAbort(err)) drawer.error = describeError(err)
    } finally {
      drawer.loading = false
    }
  }
  function closeDrawer(): void {
    drawer.open = false
  }

  // 改保留版本 / 清理之后重新拉详情：不清空内容、不闪「加载中」。
  // 勾选沿用用户的意图：新保留项移出清理，旧保留项（若还在）加入清理，其余保持原样。
  async function refreshDrawer(): Promise<DrawerRefresh> {
    const groupId = drawer.groupId
    if (!groupId) return 'failed'
    const prevKeep = drawer.detail?.recommended_file_id ?? null
    try {
      const next = await api.groups.detail(groupId, groups.task_id || scan.task_id)
      if (drawer.groupId !== groupId) return 'failed'
      const ids = new Set((next.files ?? []).map((f) => f.file_id))
      const keep = new Set((next.files ?? []).filter((f) => isRecommendedFile(f, next.recommended_file_id)).map((f) => f.file_id))
      const selected = new Set([...drawer.selected].filter((id) => ids.has(id) && !keep.has(id)))
      if (prevKeep && ids.has(prevKeep) && !keep.has(prevKeep)) selected.add(prevKeep)
      drawer.detail = next
      drawer.selected = selected
      drawer.error = null
      return 'ok'
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        drawer.open = false
        return 'gone'
      }
      if (!isAbort(err)) drawer.error = describeError(err)
      return 'failed'
    }
  }
  function toggleSelect(fileId: string): void {
    if (drawer.selected.has(fileId)) drawer.selected.delete(fileId)
    else drawer.selected.add(fileId)
    drawer.selected = new Set(drawer.selected)
  }

  // ----- 清理：预览 → 执行 -----
  // 预览只建计划（后端逐文件给出远端 / 本地动作与能否执行），确认前不改动任何文件。
  // 执行时不可执行的文件被后端跳过、不影响其余文件（clean_executor 逐项跳过 allowed=false），
  // 所以这里不再因为有 blocked 项就整批中止——那会让含 Emby 本地文件的组永远清不掉。
  async function previewClean(): Promise<void> {
    const ids = Array.from(drawer.selected)
    if (!ids.length || drawer.planBusy) return
    const taskId = groups.task_id || scan.task_id || undefined
    drawer.planBusy = true
    drawer.planError = null
    try {
      const plan = await api.clean.preview({
        file_ids: ids,
        action: 'trash',
        local_action: 'quarantine',
        ...(taskId ? { task_id: taskId } : {}),
      })
      if (!plan?.plan_id) throw new Error('清理计划创建失败：缺少 plan_id')
      drawer.plan = plan
      drawer.step = 'preview'
    } catch (err) {
      drawer.planError = describeError(err)
    } finally {
      drawer.planBusy = false
    }
  }

  function backToDetail(): void {
    drawer.step = 'detail'
    drawer.plan = null
    drawer.planError = null
  }

  async function executeCleanPlan(): Promise<CleanOutcome> {
    const plan = drawer.plan
    if (!plan) return { ok: false, cleaned: 0, skipped: 0, failed: 0, groupRemoved: false, detail: '还没有清理计划' }
    const items = (plan.items ?? []) as Array<{ allowed?: boolean; status?: string }>
    const executable = items.filter((it) => it.allowed !== false && it.status !== 'blocked').length
    const skipped = items.length - executable
    if (!executable) return { ok: false, cleaned: 0, skipped, failed: 0, groupRemoved: false, detail: '没有可清理的文件' }
    drawer.planBusy = true
    drawer.planError = null
    try {
      const result = await api.clean.execute({ plan_id: plan.plan_id })
      const cleaned = Number(result?.success_count ?? 0)
      const failed = Number(result?.failed_count ?? 0)
      backToDetail()
      const groupRemoved = (await refreshDrawer()) === 'gone'
      void loadGroups()
      const ok = failed === 0 && cleaned > 0
      return { ok, cleaned, skipped, failed, groupRemoved, ...(ok ? {} : { detail: `${failed} 个文件清理失败` }) }
    } catch (err) {
      drawer.planError = describeError(err)
      return { ok: false, cleaned: 0, skipped, failed: executable, groupRemoved: false, detail: describeError(err) }
    } finally {
      drawer.planBusy = false
    }
  }

  // ----- monitor -----
  async function loadMonitorConfig(): Promise<void> {
    try {
      monitor.config = await api.monitor.config()
      monitor.configError = null
    } catch (err) {
      if (!isAbort(err)) monitor.configError = describeError(err)
    }
  }
  async function saveMonitorConfig(cfg: MonitorConfig): Promise<{ ok: boolean; detail?: string }> {
    try {
      monitor.config = await api.monitor.saveConfig(cfg)
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  // 三份数据各自带序号：只认最后一次请求的结果（快速连切范围时，先发的慢请求不能覆盖后选的）
  const _monitorSeq: Record<MonitorSliceKey, number> = { day: 0, pending: 0, history: 0 }
  const _monitorErrors: Record<MonitorSliceKey, string | null> = { day: null, pending: null, history: null }
  function monitorQuery(key: MonitorSliceKey): { range?: MonitorLogRange; result?: MonitorLogResult[]; limit: number } {
    // 后端按 range 过滤时间窗、按 result 过滤结果、按 limit 截断（上限 200），不认 page / page_size
    if (key === 'day') return { range: '24h', limit: MONITOR_LOG_LIMIT }
    if (key === 'pending') return { result: ['pending'], limit: MONITOR_LOG_LIMIT }
    return { range: monitor.range, result: MONITOR_DONE_RESULTS, limit: MONITOR_LOG_LIMIT }
  }
  async function fetchMonitorSlice(key: MonitorSliceKey): Promise<void> {
    const seq = ++_monitorSeq[key]
    if (key === 'history') monitor.historyLoading = true
    try {
      const r = await api.monitor.logs(monitorQuery(key))
      if (seq !== _monitorSeq[key]) return
      monitor[key] = { items: r.items, total: r.total }
      _monitorErrors[key] = null
    } catch (err) {
      if (seq === _monitorSeq[key] && !isAbort(err)) _monitorErrors[key] = describeError(err)
    } finally {
      if (seq === _monitorSeq[key]) {
        if (key === 'history') monitor.historyLoading = false
        monitor.error = _monitorErrors.day ?? _monitorErrors.pending ?? _monitorErrors.history
      }
    }
  }
  // 只给页面上要显示片名的记录反查（待确认 + 处理记录）；分布图只看数量
  function loadMonitorMedia(): void {
    void loadMediaKeys([...monitor.pending.items, ...monitor.history.items].map(mediaKeyOf))
  }
  async function loadMonitorLogs(): Promise<void> {
    monitor.loading = true
    try {
      await Promise.all([fetchMonitorSlice('day'), fetchMonitorSlice('pending'), fetchMonitorSlice('history')])
    } finally {
      monitor.loading = false
      monitor.loaded = true
    }
    loadMonitorMedia()
  }
  async function loadMonitorHistory(): Promise<void> {
    await fetchMonitorSlice('history')
    loadMonitorMedia()
  }
  function setMonitorRange(range: MonitorLogRange): void {
    if (monitor.range === range) return
    monitor.range = range
    void loadMonitorHistory()
  }

  // 只改监控记录（以及之后的重复跟哪个版本比），不移动、不删除文件
  async function applyMonitorAction(
    logId: string,
    action: 'keep_new' | 'keep_old' | 'merge' | 'ignore',
  ): Promise<{ ok: boolean; detail?: string }> {
    try {
      if (action === 'keep_new') await api.monitor.keepNew(logId)
      else if (action === 'keep_old') await api.monitor.keepOld(logId)
      else if (action === 'merge') await api.monitor.merge(logId)
      else await api.monitor.ignore(logId)
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
    // 操作已成功；刷新失败只在页面上提示，不算操作失败
    await loadMonitorLogs()
    return { ok: true }
  }

  // ----- settings: templates -----
  async function loadTemplates(): Promise<void> {
    try {
      const r = await api.templates.list()
      settings.templates = r.items
      settings.active_template = r.active ?? null
    } catch (err) {
      if (!isAbort(err)) console.warn('loadTemplates:', err)
    }
  }

  // ----- composite refresh -----
  async function refreshAll(): Promise<void> {
    await Promise.all([
      loadGroups(),
      refreshActiveScan(),
      loadMonitorConfig(),
      loadMonitorLogs(),
      loadTemplates(),
    ])
  }

  const offRefresh = appStore.onRefresh(() => {
    void refreshAll()
  })

  function dispose(): void {
    offRefresh()
    stopScanPolling()
  }

  const reclaimableLabel = computed(() => kpi.reclaimable)

  return {
    ready,
    scan,
    groups,
    drawer,
    media,
    snapshotScan,
    monitor,
    settings,
    kpi,
    reclaimableLabel,
    // scan
    refreshActiveScan,
    startScan,
    cancelScan,
    pauseScan,
    resumeScan,
    startScanPolling,
    stopScanPolling,
    // groups
    loadGroups,
    setGroupsPage,
    setGroupsPageSize,
    setGroupsSort,
    setGroupsFilter,
    // drawer
    openGroup,
    closeDrawer,
    refreshDrawer,
    toggleSelect,
    previewClean,
    executeCleanPlan,
    backToDetail,
    // monitor
    loadMonitorConfig,
    saveMonitorConfig,
    loadMonitorLogs,
    setMonitorRange,
    applyMonitorAction,
    // settings
    loadTemplates,
    // composite
    refreshAll,
    dispose,
    api, // 给页面快速调用单次 mutation
  }
})
