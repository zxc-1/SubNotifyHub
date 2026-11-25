// features/hotlist/store.ts —— Hotlist 全局状态

import { defineStore } from 'pinia'
import { ref, computed, reactive } from 'vue'
import { useAppStore } from '@/stores/app'
import { AbortError, ApiError, TimeoutError } from '@/api/errors'
import { useWebSocket, type WSEvent } from '@/composables/useWebSocket'
import {
  useHotlistApi,
  type AddSubscriptionResult,
  type AutoRules,
  type BackfillResult,
  type Builtin,
  type MutationResult,
  type Snapshot,
  type Subscription,
} from './api'
import { countRulesDiff, normalizeRules } from './utils'
import { rulesPatch, ruleValidationErrors, subscriptionPrecondition, type FetchState, type ListKind } from './hotlistView'

const HOTLIST_SNAPSHOTS_CHANNEL = 'hotlist.snapshots'
const HOTLIST_DEGRADED_REFRESH_MS = 15_000

interface FilterState {
  search: string
  /** 抓取状态。暂停不算抓取状态（暂停的订阅照常抓取），由卡片上的「已暂停」显示，见 hotlistView isPaused */
  status: '' | FetchState
  /** 榜单类型（按 list_key 前缀） */
  kind: '' | ListKind
}

export type BackfillOutcome =
  | { ok: true; result: BackfillResult }
  | { ok: false; detail?: string; timeout?: boolean }

export type AddOutcome =
  | { ok: true; result: AddSubscriptionResult }
  | { ok: false; detail?: string; timeout?: boolean }

interface DrawerState {
  open: boolean
  listKey: string | null
  chatId: number | null
}

interface EditingState {
  open: boolean
  listKey: string | null
  chatId: number | null
}

interface AddModalState {
  open: boolean
}

interface DirtyState {
  initialized: boolean
  original: AutoRules
  current: AutoRules
}

function deepClone<T>(v: T): T {
  return JSON.parse(JSON.stringify(v ?? null)) as T
}

function isAbort(err: unknown): boolean {
  return err instanceof AbortError
}

function describeError(err: unknown): string {
  if (err instanceof Error) return err.message
  return String(err)
}

export const useHotlistStore = defineStore('hotlist', () => {
  const api = useHotlistApi()
  const appStore = useAppStore()
  const ws = useWebSocket()

  const subs = ref<Subscription[]>([])
  const builtins = ref<Builtin[]>([])
  const snapshots = ref<Record<string, Snapshot>>({})
  const ignoreCounts = ref<Record<string, number>>({})
  const defaultRules = ref<AutoRules>({})
  const prefChatId = ref<number>(0)
  // 运行配置（后端缺省值）：页面据此写「多久检查一次」「会不会建订阅」，不写死
  const hotlistEnabled = ref(true)
  const autoCreateEnabled = ref(true)
  const pollIntervalSec = ref(3600)

  const ready = ref(false)
  const loading = ref(false)
  const error = ref<string | null>(null)
  const degradedDetail = ref<string | null>(null)

  let _wsOff: (() => void) | null = null
  let _wsDegradedOff: (() => void) | null = null
  let _degradedRefreshTimer: ReturnType<typeof setInterval> | null = null
  let _degradedRefreshRunning = false
  let listRequest = 0

  const filters = reactive<FilterState>({
    search: '',
    status: '',
    kind: '',
  })

  const drawer = reactive<DrawerState>({ open: false, listKey: null, chatId: null })
  const editing = reactive<EditingState>({ open: false, listKey: null, chatId: null })
  const addModal = reactive<AddModalState>({ open: false })

  const dirty = reactive<DirtyState>({
    initialized: false,
    original: {},
    current: {},
  })

  const dirtyDiffCount = computed(() => countRulesDiff(dirty.original, dirty.current))
  const dirtyActive = computed(() => dirtyDiffCount.value > 0)

  function snapshotFor(listKey: string): Snapshot | undefined {
    return snapshots.value[listKey]
  }

  function ignoreCountFor(chatId: number, listKey: string): number {
    // 键格式与后端 count_ignores_bulk 一致："<chat_id>::<list_key>"
    return ignoreCounts.value[`${chatId}::${listKey}`] ?? 0
  }

  function subscribedKeys(): Set<string> {
    return new Set(subs.value.map((s) => s.list_key))
  }

  // 发现榜单页只管理默认会话（TG_CHAT_ID）的订阅；同一榜单在其他会话的订阅不算、也不会被它删掉。
  function prefSubscription(listKey: string): Subscription | undefined {
    if (!prefChatId.value) return undefined
    return subs.value.find((s) => s.list_key === listKey && Number(s.chat_id) === prefChatId.value)
  }

  async function loadList(): Promise<void> {
    const request = ++listRequest
    loading.value = true
    error.value = null
    degradedDetail.value = null
    try {
      const data = await api.fetchList()
      if (request !== listRequest) return
      subs.value = data.subscriptions ?? []
      builtins.value = data.builtins ?? []
      snapshots.value = data.snapshots ?? {}
      ignoreCounts.value = data.ignores ?? data.ignore_counts ?? {}
      defaultRules.value = data.default_rules ?? {}
      prefChatId.value = Number(data.pref_chat_id ?? 0) || 0
      hotlistEnabled.value = data.hotlist_enabled !== false
      autoCreateEnabled.value = data.auto_create_enabled !== false
      pollIntervalSec.value = Number(data.poll_interval_sec) > 0 ? Number(data.poll_interval_sec) : 3600
      if (!dirty.initialized) {
        dirty.original = deepClone(defaultRules.value)
        dirty.current = deepClone(defaultRules.value)
        dirty.initialized = true
      }
      if (data.degraded) degradedDetail.value = data.detail ?? '热榜数据降级返回'
      ready.value = true
      appStore.markSynced()
      startRealtimeSnapshotUpdates()
    } catch (err) {
      if (request === listRequest && !isAbort(err)) error.value = describeError(err)
    } finally {
      if (request === listRequest) loading.value = false
    }
  }

  function startRealtimeSnapshotUpdates(): void {
    if (_wsOff == null) {
      _wsOff = ws.subscribe(HOTLIST_SNAPSHOTS_CHANNEL, _onSnapshotWsEvent)
    }
    if (_wsDegradedOff == null) {
      _wsDegradedOff = ws.onDegradedChange((degraded) => {
        if (degraded) startDegradedSnapshotRefresh(true)
        else stopDegradedSnapshotRefresh()
      })
    }
    if (ws.state.degraded) startDegradedSnapshotRefresh()
  }

  function stopRealtimeSnapshotUpdates(): void {
    if (_wsOff != null) {
      _wsOff()
      _wsOff = null
    }
    if (_wsDegradedOff != null) {
      _wsDegradedOff()
      _wsDegradedOff = null
    }
    stopDegradedSnapshotRefresh()
  }

  async function refreshListForDegradedWs(): Promise<void> {
    if (_degradedRefreshRunning) return
    _degradedRefreshRunning = true
    try {
      await loadList()
    } finally {
      _degradedRefreshRunning = false
    }
  }

  function startDegradedSnapshotRefresh(immediate = false): void {
    if (immediate) void refreshListForDegradedWs()
    if (_degradedRefreshTimer != null) return
    _degradedRefreshTimer = setInterval(() => {
      void refreshListForDegradedWs()
    }, HOTLIST_DEGRADED_REFRESH_MS)
  }

  function stopDegradedSnapshotRefresh(): void {
    if (_degradedRefreshTimer != null) {
      clearInterval(_degradedRefreshTimer)
      _degradedRefreshTimer = null
    }
  }

  function _onSnapshotWsEvent(evt: WSEvent): void {
    const snapshot = (evt.data?.snapshot ?? null) as Snapshot | null
    if (snapshot == null || !snapshot.list_key) return
    patchSnapshot(snapshot)
  }

  function patchSnapshot(fresh: Snapshot): void {
    const listKey = fresh.list_key
    if (!listKey) return
    const existing = snapshots.value[listKey]

    if (fresh.status === 'success') {
      snapshots.value[listKey] = {
        list_key: listKey,
        list_title: fresh.list_title ?? existing?.list_title ?? '',
        last_success_ts: fresh.last_success_ts ?? 0,
        last_items: fresh.last_items ?? [],
        last_hash: fresh.last_hash ?? '',
        last_error_ts: existing?.last_error_ts ?? 0,
        last_error_reason: existing?.last_error_reason ?? '',
        last_error_detail: existing?.last_error_detail ?? '',
      }
    } else if (fresh.status === 'error') {
      snapshots.value[listKey] = {
        list_key: listKey,
        list_title: existing?.list_title ?? '',
        last_success_ts: existing?.last_success_ts ?? 0,
        last_items: existing?.last_items ?? [],
        last_hash: existing?.last_hash ?? '',
        last_error_ts: fresh.last_error_ts ?? 0,
        last_error_reason: fresh.last_error_reason ?? '',
        last_error_detail: fresh.last_error_detail ?? '',
      }
    }
  }

  // 4 个 mutation 统一返回 {ok, detail} —— 后端经 envelope 中间件 _strip_ok_field 后
  // 成功体里没有 ok 字段，失败走 HTTPException → ApiError throw；这里 try/catch 兜底，
  // 让 BuiltinsPage / MySubsPage 现有的 r?.ok === false 检查在网络/HTTP 错误时真正生效。
  // addSubscription 另把后端结果（是否已订阅过、带上当前前 N 名的处理结果）放在 result 里。
  async function addSubscription(input: Parameters<typeof api.addSubscription>[0]): Promise<AddOutcome> {
    try {
      const result = await api.addSubscription(input)
      return { ok: true, result: result ?? {} }
    } catch (err) {
      // 超时只是没等到结果：订阅多半已经建好，带上当前前 N 名时后端可能还在处理
      if (err instanceof TimeoutError) return { ok: false, timeout: true }
      return { ok: false, detail: describeError(err) }
    }
  }

  async function removeSubscription(
    chatId: number,
    listKey: string,
  ): Promise<{ ok: boolean; detail?: string }> {
    try {
      await api.deleteSubscription(chatId, listKey)
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  async function patchSubscription(
    chatId: number,
    listKey: string,
    patch: Parameters<typeof api.patchSubscription>[2],
    expected?: Parameters<typeof api.patchSubscription>[3],
  ): Promise<{ ok: boolean; detail?: string; status?: number; result?: MutationResult }> {
    try {
      // result 里有恢复时的补抓提示（backfill_reset / paused_pending），页面据此提示
      const result = expected ? await api.patchSubscription(chatId, listKey, patch, expected) : await api.patchSubscription(chatId, listKey, patch)
      return { ok: true, result: result ?? {} }
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) return { ok: false, status: 409, detail: '规则已变化或订阅已重建，草稿已保留。请重新加载规则，确认后再保存。' }
      if (err instanceof ApiError && err.status === 404) return { ok: false, status: 404, detail: '这个订阅已被删除，草稿已保留。请关闭抽屉并刷新列表。' }
      return { ok: false, detail: describeError(err) }
    }
  }

  async function backfillNext(chatId: number, listKey: string): Promise<BackfillOutcome> {
    try {
      const result = await api.backfillNext(chatId, listKey)
      return { ok: true, result: result ?? {} }
    } catch (err) {
      // 超时只是没等到结果：后端还在跑，这一页可能已经建了订阅、游标也可能已推进
      if (err instanceof TimeoutError) return { ok: false, timeout: true }
      return { ok: false, detail: describeError(err) }
    }
  }

  // 后端没有批量 patch：逐个写回，失败的记下来给页面列出，不中断其余；表单不管的规则（类型标签等）原样保留
  async function applyRulesTo(
    targets: Subscription[],
    managed: AutoRules,
    onProgress?: (done: number, total: number) => void,
  ): Promise<{ applied: number; failed: Array<{ sub: Subscription; detail: string }> }> {
    const failed: Array<{ sub: Subscription; detail: string }> = []
    let applied = 0
    for (const [i, sub] of targets.entries()) {
      const patch = rulesPatch(sub.filters?.auto_rules, managed)
      const invalid = ruleValidationErrors(patch.auto_rules)
      const r = invalid.length ? { ok: false, detail: invalid.join('；'), status: undefined } : await patchSubscription(Number(sub.chat_id), sub.list_key, patch, subscriptionPrecondition(sub))
      if (r.ok) applied += 1
      else failed.push({ sub, detail: r.status === 409 ? '规则已变化或订阅已重建，本项没有写入。请关闭批量抽屉，刷新列表重新加载，再打开核对并确认应用。' : r.detail ?? '保存失败' })
      onProgress?.(i + 1, targets.length)
    }
    if (applied) await loadList()
    return { applied, failed }
  }

  function setDirtyField<K extends keyof AutoRules>(
    field: K,
    value: AutoRules[K] | undefined,
  ): void {
    const next = { ...dirty.current } as AutoRules
    if (value === undefined || value === null || (value as unknown) === '') {
      delete (next as Record<string, unknown>)[field as string]
    } else {
      ;(next as Record<string, unknown>)[field as string] = value
    }
    dirty.current = next
  }

  function discardDirty(): void {
    dirty.current = deepClone(dirty.original)
  }

  async function saveDirty(): Promise<{ ok: boolean; detail?: string }> {
    const invalid = ruleValidationErrors(dirty.current)
    if (invalid.length) return { ok: false, detail: invalid.join('；') }
    const cur = normalizeRules(dirty.current)
    try {
      const r = await api.saveDefaultRules(cur)
      const saved = r.rules ?? cur
      defaultRules.value = saved
      dirty.original = deepClone(saved)
      if (countRulesDiff(dirty.current, cur) === 0) dirty.current = deepClone(saved)
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  const offRefresh = appStore.onRefresh(() => {
    void loadList()
  })

  function dispose(): void {
    listRequest++
    loading.value = false
    stopRealtimeSnapshotUpdates()
    offRefresh()
  }

  // ----- 订阅列表分页（filtered 在组件侧，store 只持有页码/页大小与重置语义） -----
  const subsPage = ref(1)
  const subsPageSize = ref(24)

  function setSubsPage(p: number): void {
    subsPage.value = Math.max(1, Math.floor(p))
  }

  // 搜索变化回到第一页，避免停在空页
  function setFilterSearch(q: string): void {
    filters.search = q
    subsPage.value = 1
  }

  function resetFilters(): void {
    filters.search = ''
    filters.status = ''
    filters.kind = ''
    subsPage.value = 1
  }

  function openDrawer(listKey: string, chatId: number): void {
    drawer.open = true
    drawer.listKey = listKey
    drawer.chatId = chatId
  }
  function closeDrawer(): void {
    drawer.open = false
  }

  function openEditing(listKey: string, chatId: number): void {
    editing.open = true
    editing.listKey = listKey
    editing.chatId = chatId
  }
  function closeEditing(): void {
    editing.open = false
  }

  function openAddModal(): void {
    addModal.open = true
  }
  function closeAddModal(): void {
    addModal.open = false
  }

  return {
    subs,
    builtins,
    snapshots,
    ignoreCounts,
    defaultRules,
    prefChatId,
    hotlistEnabled,
    autoCreateEnabled,
    pollIntervalSec,
    ready,
    loading,
    error,
    degradedDetail,
    filters,
    subsPage,
    subsPageSize,
    setSubsPage,
    setFilterSearch,
    drawer,
    editing,
    addModal,
    dirty,
    dirtyDiffCount,
    dirtyActive,
    snapshotFor,
    ignoreCountFor,
    subscribedKeys,
    prefSubscription,
    loadList,
    addSubscription,
    removeSubscription,
    patchSubscription,
    backfillNext,
    applyRulesTo,
    setDirtyField,
    discardDirty,
    saveDirty,
    resetFilters,
    openDrawer,
    closeDrawer,
    openEditing,
    closeEditing,
    openAddModal,
    closeAddModal,
    dispose,
  }
})
