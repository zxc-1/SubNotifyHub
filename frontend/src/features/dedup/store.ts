// features/dedup/store.ts —— Dedup 全局状态
// 分区：scan / groups / drawer / monitor / settings(templates) / kpi。

import { defineStore } from 'pinia'
import { ref, reactive, computed } from 'vue'
import { useAppStore } from '@/stores/app'
import { useWebSocket, type WSEvent } from '@/composables/useWebSocket'
import { AbortError } from '@/api/errors'
import {
  useDedupApi,
  type GroupListItem,
  type GroupDetail,
  type MonitorConfig,
  type MonitorLog,
  type ScanStartInput,
  type ScanStatus,
  type ScanTarget,
  type TemplateItem,
} from './api'
import { isTerminalScan } from './utils'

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
  selected: Set<string>
  loading: boolean
  error: string | null
}

interface MonitorState {
  config: MonitorConfig | null
  logs: MonitorLog[]
  total: number
  range: '24h' | '7d' | '30d'
  loading: boolean
  error: string | null
}

interface SettingsState {
  templates: TemplateItem[]
  active_template: string | null
}

interface KpiState {
  groups: number
  files: number
  reclaimable: number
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
    page_size: 50,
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
  })

  const monitor = reactive<MonitorState>({
    config: null,
    logs: [],
    total: 0,
    range: '24h',
    loading: false,
    error: null,
  })

  const settings = reactive<SettingsState>({
    templates: [],
    active_template: null,
  })

  const kpi = reactive<KpiState>({ groups: 0, files: 0, reclaimable: 0, last_scan_at: 0 })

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
      kpi.groups = r.total
      kpi.files = r.items.reduce((acc, g) => acc + (g.file_count ?? 0), 0)
      kpi.reclaimable = r.items.reduce((acc, g) => acc + (g.reclaimable_size ?? 0), 0)
      ready.value = true
      appStore.markSynced()
    } catch (err) {
      if (!isAbort(err)) groups.error = describeError(err)
    } finally {
      groups.loading = false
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
  async function openGroup(groupId: string): Promise<void> {
    drawer.open = true
    drawer.groupId = groupId
    drawer.detail = null
    drawer.selected = new Set()
    drawer.loading = true
    drawer.error = null
    try {
      drawer.detail = await api.groups.detail(groupId, groups.task_id || scan.task_id)
    } catch (err) {
      if (!isAbort(err)) drawer.error = describeError(err)
    } finally {
      drawer.loading = false
    }
  }
  function closeDrawer(): void {
    drawer.open = false
  }
  function toggleSelect(fileId: string): void {
    if (drawer.selected.has(fileId)) drawer.selected.delete(fileId)
    else drawer.selected.add(fileId)
    drawer.selected = new Set(drawer.selected)
  }

  async function executeTrashPlan(fileIds: string[]): Promise<void> {
    const taskId = groups.task_id || scan.task_id || undefined
    const plan = await api.clean.preview({
      file_ids: fileIds,
      action: 'trash',
      local_action: 'quarantine',
      ...(taskId ? { task_id: taskId } : {}),
    })
    if (!plan?.plan_id) throw new Error('清理计划创建失败：缺少 plan_id')
    const summary = plan.summary ?? {}
    const blockedFromItems = (plan.items ?? []).filter(
      (item) => item.allowed === false || item.status === 'blocked',
    ).length
    const blockedCount = Math.max(
      Number(summary.blocked_items ?? 0),
      blockedFromItems,
      fileIds.length - Number(summary.executable_items ?? fileIds.length),
    )
    if (blockedCount > 0) {
      throw new Error(`${blockedCount} 个文件无法清理，请刷新扫描结果`)
    }
    const result = await api.clean.execute({ plan_id: plan.plan_id })
    const successCount = Number(result?.success_count ?? 0)
    const failedCount = Number(result?.failed_count ?? 0)
    if (result?.status !== 'completed' || successCount < 1 || failedCount > 0) {
      throw new Error(`清理失败：${failedCount > 0 ? `${failedCount} 个文件未清理` : '没有可清理的文件'}`)
    }
  }

  async function cleanFiles(fileIds: string[]): Promise<void> {
    const normalized = fileIds.map((fileId) => String(fileId).trim()).filter(Boolean)
    if (!normalized.length) throw new Error('没有可清理的文件')
    await executeTrashPlan(normalized)
  }

  async function cleanSelected(): Promise<{ ok: boolean; detail?: string }> {
    const ids = Array.from(drawer.selected)
    if (!ids.length) return { ok: false, detail: '没有选中文件' }
    try {
      await cleanFiles(ids)
      drawer.selected = new Set()
      await openGroup(drawer.groupId!)
      await loadGroups()
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  // ----- monitor -----
  async function loadMonitorConfig(): Promise<void> {
    try {
      monitor.config = await api.monitor.config()
    } catch (err) {
      if (!isAbort(err)) monitor.error = describeError(err)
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
  async function loadMonitorLogs(): Promise<void> {
    monitor.loading = true
    monitor.error = null
    try {
      // 后端按 range 过滤时间窗、按 limit 截断（上限 200），不认 page / page_size
      const r = await api.monitor.logs({ range: monitor.range, limit: MONITOR_LOG_LIMIT })
      monitor.logs = r.items
      monitor.total = r.total
    } catch (err) {
      if (!isAbort(err)) monitor.error = describeError(err)
    } finally {
      monitor.loading = false
    }
  }
  function setMonitorRange(range: MonitorState['range']): void {
    monitor.range = range
    void loadMonitorLogs()
  }

  async function applyMonitorAction(
    logId: string,
    action: 'keep_new' | 'keep_old' | 'merge' | 'ignore',
  ): Promise<{ ok: boolean; detail?: string }> {
    try {
      if (action === 'keep_new') await api.monitor.keepNew(logId)
      else if (action === 'keep_old') await api.monitor.keepOld(logId)
      else if (action === 'merge') await api.monitor.merge(logId)
      else await api.monitor.ignore(logId)
      await loadMonitorLogs()
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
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
    toggleSelect,
    cleanFiles,
    cleanSelected,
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
