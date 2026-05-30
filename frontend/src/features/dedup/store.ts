// features/dedup/store.ts —— Dedup 全局状态
// 分区：scan / groups / drawer / monitor / settings(templates|schedule|notify|whitelist|operations|pending) / kpi。

import { defineStore } from 'pinia'
import { ref, reactive, computed } from 'vue'
import { useAppStore } from '@/stores/app'
import { AbortError } from '@/api/errors'
import {
  useDedupApi,
  type GroupListItem,
  type GroupDetail,
  type MonitorConfig,
  type MonitorLog,
  type NotifyConfig,
  type OperationItem,
  type PendingItem,
  type ScanStartInput,
  type ScanStatus,
  type ScheduleConfig,
  type ScanTarget,
  type TemplateItem,
  type WhitelistItem,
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

interface PagedSection<T> {
  items: T[]
  total: number
  page: number
  page_size: number
  loading: boolean
}

interface SettingsState {
  templates: TemplateItem[]
  active_template: string | null
  schedule: ScheduleConfig | null
  notify: NotifyConfig | null
  whitelist: PagedSection<WhitelistItem>
  operations: PagedSection<OperationItem>
  pending: PagedSection<PendingItem>
  pendingSelected: Set<string>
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

function emptyPaged<T>(pageSize = 20): PagedSection<T> {
  return { items: [], total: 0, page: 1, page_size: pageSize, loading: false }
}

export const useDedupStore = defineStore('dedup', () => {
  const api = useDedupApi()
  const appStore = useAppStore()

  // ----- state -----
  const ready = ref(false)
  const scan = reactive<ScanState>({
    status: 'idle',
    target: 'all',
    options: { video_only: true, recursive: true, path_filter: '', scope_cid: null, emby_library: null },
    total: 0,
    scanned: 0,
    found_groups: 0,
    current_path: '',
    started_at: 0,
    task_id: null,
  })

  const groups = reactive<GroupsState>({
    items: [],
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
    schedule: null,
    notify: null,
    whitelist: emptyPaged<WhitelistItem>(),
    operations: emptyPaged<OperationItem>(),
    pending: emptyPaged<PendingItem>(),
    pendingSelected: new Set(),
  })

  const kpi = reactive<KpiState>({ groups: 0, files: 0, reclaimable: 0, last_scan_at: 0 })

  // ----- scan -----
  let _scanPoll: ReturnType<typeof setInterval> | null = null
  let _scanSSE: EventSource | null = null
  let _sseRetries = 0
  const MAX_SSE_RETRIES = 3

  async function refreshActiveScan(): Promise<void> {
    try {
      const r = await api.scan.active()
      if (r.active && r.status) applyScanStatus(r.status)
      else if (!r.active) {
        scan.status = scan.status === 'running' ? 'idle' : scan.status
        scan.task_id = null
      }
    } catch (err) {
      if (!isAbort(err)) console.warn('refreshActiveScan failed:', err)
    }
  }

  function applyScanStatus(status: ScanStatus): void {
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
    // 优先 SSE，失败回退轮询
    if (typeof EventSource !== 'undefined' && _sseRetries < MAX_SSE_RETRIES) {
      _startScanSSE(scan.task_id)
    } else {
      _startPollFallback()
    }
  }

  function _startScanSSE(taskId: string): void {
    stopScanPolling()
    const url = api.scan.sseUrl(taskId)
    _scanSSE = new EventSource(url)

    _scanSSE.addEventListener('progress', (e: MessageEvent) => {
      _sseRetries = 0
      try {
        const data = JSON.parse(e.data)
        _applySseProgress(data)
      } catch { /* ignore parse errors */ }
    })

    _scanSSE.addEventListener('complete', (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data)
        _applySseProgress(data)
        scan.status = String(data.status ?? 'completed')
      } catch { /* ignore */ }
      stopScanPolling()
      kpi.last_scan_at = Date.now()
      void loadGroups()
    })

    _scanSSE.addEventListener('scan_error', (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data)
        scan.status = 'error'
        console.warn('scan SSE error:', data.message)
      } catch { /* ignore */ }
      stopScanPolling()
    })

    _scanSSE.onerror = () => {
      _sseRetries++
      _closeScanSSE()
      if (_sseRetries < MAX_SSE_RETRIES && scan.task_id) {
        // 重连
        setTimeout(() => {
          if (scan.task_id) _startScanSSE(scan.task_id)
        }, Math.min(1000 * 2 ** _sseRetries, 10000))
      } else {
        // 回退轮询
        console.warn('scan SSE failed, fallback to polling')
        _startPollFallback()
      }
    }
  }

  function _closeScanSSE(): void {
    if (_scanSSE) {
      _scanSSE.close()
      _scanSSE = null
    }
  }

  function _startPollFallback(): void {
    stopScanPolling()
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
    _closeScanSSE()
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
  async function loadGroups(): Promise<void> {
    groups.loading = true
    groups.error = null
    try {
      const r = await api.groups.list({
        page: groups.page,
        page_size: groups.page_size,
        sort: groups.sort,
        media_type: groups.filters.media_type || undefined,
        match_type: groups.filters.match_type || undefined,
        path_filter: groups.filters.path_filter || undefined,
      })
      groups.items = r.items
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
      drawer.detail = await api.groups.detail(groupId)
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

  async function cleanSelected(): Promise<{ ok: boolean; detail?: string }> {
    const ids = Array.from(drawer.selected)
    if (!ids.length) return { ok: false, detail: '没有选中文件' }
    try {
      await api.clean.execute({ file_ids: ids })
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
      const r = await api.monitor.logs({ range: monitor.range, page: 1, page_size: 100 })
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

  // ----- settings: templates / schedule / notify -----
  async function loadTemplates(): Promise<void> {
    try {
      const r = await api.templates.list()
      settings.templates = r.items
      settings.active_template = r.active ?? null
    } catch (err) {
      if (!isAbort(err)) console.warn('loadTemplates:', err)
    }
  }
  async function loadSchedule(): Promise<void> {
    try {
      settings.schedule = await api.schedule.config()
    } catch (err) {
      if (!isAbort(err)) console.warn('loadSchedule:', err)
    }
  }
  async function saveSchedule(cfg: ScheduleConfig): Promise<{ ok: boolean; detail?: string }> {
    try {
      settings.schedule = await api.schedule.saveConfig(cfg)
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }
  async function loadNotify(): Promise<void> {
    try {
      settings.notify = await api.notify.config()
    } catch (err) {
      if (!isAbort(err)) console.warn('loadNotify:', err)
    }
  }
  async function saveNotify(cfg: NotifyConfig): Promise<{ ok: boolean; detail?: string }> {
    try {
      settings.notify = await api.notify.saveConfig(cfg)
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  // ----- settings: paged lists -----
  async function loadWhitelist(): Promise<void> {
    settings.whitelist.loading = true
    try {
      const r = await api.whitelist.list({
        page: settings.whitelist.page,
        page_size: settings.whitelist.page_size,
      })
      settings.whitelist.items = r.items
      settings.whitelist.total = r.total
    } finally {
      settings.whitelist.loading = false
    }
  }
  async function loadOperations(): Promise<void> {
    settings.operations.loading = true
    try {
      const r = await api.operations.list({
        page: settings.operations.page,
        page_size: settings.operations.page_size,
      })
      settings.operations.items = r.items
      settings.operations.total = r.total
    } finally {
      settings.operations.loading = false
    }
  }
  async function loadPending(): Promise<void> {
    settings.pending.loading = true
    try {
      const r = await api.pending.list({
        page: settings.pending.page,
        page_size: settings.pending.page_size,
      })
      settings.pending.items = r.items
      settings.pending.total = r.total
    } finally {
      settings.pending.loading = false
    }
  }
  function togglePendingSelect(id: string): void {
    if (settings.pendingSelected.has(id)) settings.pendingSelected.delete(id)
    else settings.pendingSelected.add(id)
    settings.pendingSelected = new Set(settings.pendingSelected)
  }
  function clearPendingSelect(): void {
    settings.pendingSelected = new Set()
  }

  // ----- composite refresh -----
  async function refreshAll(): Promise<void> {
    await Promise.all([
      loadGroups(),
      refreshActiveScan(),
      loadMonitorConfig(),
      loadMonitorLogs(),
      loadTemplates(),
      loadSchedule(),
      loadNotify(),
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
    setGroupsSort,
    setGroupsFilter,
    // drawer
    openGroup,
    closeDrawer,
    toggleSelect,
    cleanSelected,
    // monitor
    loadMonitorConfig,
    saveMonitorConfig,
    loadMonitorLogs,
    setMonitorRange,
    applyMonitorAction,
    // settings
    loadTemplates,
    loadSchedule,
    saveSchedule,
    loadNotify,
    saveNotify,
    loadWhitelist,
    loadOperations,
    loadPending,
    togglePendingSelect,
    clearPendingSelect,
    // composite
    refreshAll,
    dispose,
    api, // 给页面快速调用单次 mutation
  }
})
