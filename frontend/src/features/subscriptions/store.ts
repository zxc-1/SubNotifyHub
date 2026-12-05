// features/subscriptions/store.ts —— 订阅页的数据（设计 6.2、4.3、4.4）
//
// - 订阅按 ID 缓存，列表和详情共用。列表 /subscriptions 按筛选、游标分页，后端按 subscription_id 排序。
// - 事件：subscription.updated 带 revision 的（新建、修改、暂停、恢复、归档）按版本合并生命周期，再补读详情；
//   一轮运行结束的那条不带 revision，直接补读。订阅类任务的 job.* 带 subscription_id：subscription.run（重找也是）
//   更新卡片上的当前任务，新的一轮和结束时补读；任何订阅类任务结束都让详情页重读季集、运行记录和自选来源。
// - 列表里没有的订阅有了变化：落在已加载范围里的补读，符合筛选就按 ID 插进去；不符合筛选的（如归档）移走。
// - 事件流：列表响应带 event_cursor。直接打开详情、事件流还没开时，先读一页列表拿游标，再读订阅。
//   离开订阅页 2 秒后才退订，列表和详情来回切不断流；别的页面还在用事件流时不关。
// - 写请求：一次意图一个幂等键；结果未知时再点同一个动作沿用原来的键（同任务中心）。
//   版本冲突时先重读订阅再把错误交给页面，页面提示「已被其他操作修改」。
import { defineStore } from 'pinia'
import { computed, reactive, ref } from 'vue'
import { AbortError, ApiError } from '@/api/errors'
import { cooldownFromError } from '@/api/media/cooldown'
import { useMediaEvents, type MediaEvent } from '@/api/media/events'
import { forgetPending, reviseIntent, type WriteIntent } from '@/api/media/request'
import { RevisionGate } from '@/api/media/revision'
import { isTerminal } from '@/features/media/jobPresentation'
import type {
  BatchEditResult,
  CleanupPreview,
  JobReceipt,
  ManualSourceChange,
  ReceiptView,
  RefetchScope,
  SubscriptionCreateBody,
  SubscriptionCreateResult,
  SubscriptionPage,
  SubscriptionPatch,
  SubscriptionView,
} from '@/types/media'
import {
  useSubscriptionsApi,
  type BatchAction,
  type Lifecycle,
  type MediaType,
  type SourceChanges,
  type SourceInput,
  type SubscriptionsQuery,
} from './api'
import { subscriptionTitle } from './subscriptionView'

export interface ListFilters {
  title: string
  /** 空：全部（不含已归档，同后端默认） */
  lifecycle: '' | Lifecycle
  media_type: '' | MediaType
  binding_id: string
  progress: '' | 'complete' | 'incomplete'
}

export const EMPTY_FILTERS: Readonly<ListFilters> = Object.freeze({
  title: '',
  lifecycle: '',
  media_type: '',
  binding_id: '',
  progress: '',
})
/** 海报墙一排 2～6 张，60 都能排满 */
export const LIST_LIMIT = 60
/** 后端批量接口一次最多 200 项 */
export const BATCH_LIMIT = 200
const RUN_KIND = 'subscription.run'
const EVENT_TYPES = ['subscription.updated', 'job.created', 'job.updated', 'job.finished']
const LIFECYCLES: ReadonlySet<string> = new Set<Lifecycle>(['active', 'paused', 'archived'])
const BATCH_LIFECYCLE: Record<BatchAction, Lifecycle> = {
  pause: 'paused',
  resume: 'active',
  archive: 'archived',
}
/** 补读详情攒 300 毫秒一起发，一次最多 20 个，剩下的下一轮 */
const REFETCH_FLUSH_MS = 300
const MAX_DETAIL_FETCH = 20
const STOP_GRACE_MS = 2_000
const DEGRADED_POLL_MS = 5_000

/** 结果未知、429 倒计时都按这个键记：动作 + 订阅 */
export function subKey(action: string, id: string): string {
  return `subscription:${action}:${id}`
}

type SubRef = Pick<SubscriptionView, 'subscription_id' | 'revision'>

export const useSubscriptionsStore = defineStore('subscriptions', () => {
  const net = useSubscriptionsApi()
  const stream = useMediaEvents()

  const byId = ref<Record<string, SubscriptionView>>({})
  const order = ref<string[]>([])
  const nextCursor = ref<string | null>(null)
  const listLoading = ref(false)
  const listLoaded = ref(false)
  const listError = ref<unknown>(null)
  const filters = reactive<ListFilters>({ ...EMPTY_FILTERS })
  /** 订阅的季集、运行记录、自选来源可能变了；详情页看着它重读 */
  const changes = reactive<Record<string, number>>({})
  /** 结果还不确定的写请求，按 subKey 记 */
  const intents = reactive(new Map<string, WriteIntent>())

  const gate = new RevisionGate()
  const jobGate = new RevisionGate()
  /** 打开着的详情 */
  const watched = new Set<string>()
  const refetchIds = new Set<string>()
  const refreshing = new Map<string, Promise<SubscriptionView | null>>()
  const refreshAgain = new Set<string>()
  const offs: Array<() => void> = []
  let generation = 0
  let listController: AbortController | null = null
  let flushTimer: ReturnType<typeof setTimeout> | null = null
  let stopTimer: ReturnType<typeof setTimeout> | null = null
  let pollTimer: ReturnType<typeof setInterval> | null = null
  let consumers = 0

  const list = computed(() =>
    order.value.map((id) => byId.value[id]).filter((s): s is SubscriptionView => Boolean(s)),
  )

  // ---- 缓存和列表 ----

  /**
   * 读到的订阅；比已知的版本旧就不用。列表页读到的不按前端的筛选判断去留（以后端为准），
   * 单个补读的才按筛选插进或移出列表。
   */
  function upsert(sub: SubscriptionView, sync = true): SubscriptionView {
    const id = sub.subscription_id
    const known = byId.value[id]
    const seen = gate.peek(id)
    if (known && seen !== undefined && seen > sub.revision) return known
    gate.set(id, sub.revision)
    // 补读时发现这一轮已经结束（降级时没有 job.finished）：一样让详情页重读
    if (known?.latest_job_state && sub.latest_job_state !== known.latest_job_state) {
      if (sub.latest_job_state && isTerminal(sub.latest_job_state)) bump(id)
    }
    if (sync) place(sub)
    else byId.value[id] = sub
    return sub
  }

  function place(sub: SubscriptionView): void {
    byId.value[sub.subscription_id] = sub
    syncMembership(sub)
  }

  /** 不符合当前筛选的移出列表；符合、又落在已加载范围里的按 ID 插进去（后端按 ID 排序） */
  function syncMembership(sub: SubscriptionView): void {
    if (!listLoaded.value) return
    const id = sub.subscription_id
    const index = order.value.indexOf(id)
    const fits = matches(sub)
    if (index >= 0 && !fits) order.value = order.value.filter((x) => x !== id)
    else if (index < 0 && fits && withinLoaded(id)) {
      const at = order.value.findIndex((x) => x > id)
      const next = [...order.value]
      next.splice(at < 0 ? next.length : at, 0, id)
      order.value = next
    }
  }

  /** 同后端 stores/subscriptions.py 的条件；完成度要看季集，前端判断不了，不参与 */
  function matches(sub: SubscriptionView): boolean {
    if (filters.lifecycle ? sub.lifecycle !== filters.lifecycle : sub.lifecycle === 'archived')
      return false
    if (filters.media_type && sub.media_type !== filters.media_type) return false
    if (filters.binding_id && sub.target.binding_id !== filters.binding_id) return false
    const q = filters.title.trim().toLowerCase()
    if (!q) return true
    return sub.title.toLowerCase().includes(q) || (sub.display_name ?? '').toLowerCase().includes(q)
  }

  function withinLoaded(id: string): boolean {
    if (nextCursor.value === null) return true
    const last = order.value[order.value.length - 1]
    return last !== undefined && id < last
  }

  function query(cursor: string | null): SubscriptionsQuery {
    const q: SubscriptionsQuery = { limit: LIST_LIMIT }
    const title = filters.title.trim()
    if (title) q.title = title
    if (filters.lifecycle) q.lifecycle = filters.lifecycle
    if (filters.media_type) q.media_type = filters.media_type
    if (filters.binding_id) q.binding_id = filters.binding_id
    if (filters.progress) q.progress = filters.progress
    if (cursor) q.cursor = cursor
    return q
  }

  /** 从第一页读；返回列表给的 event_cursor（读失败、被新的读取顶掉时为 null） */
  async function loadList(): Promise<number | null> {
    return fetchList(false)
  }

  async function loadMore(): Promise<void> {
    if (nextCursor.value === null || listLoading.value) return
    await fetchList(true)
  }

  async function fetchList(append: boolean): Promise<number | null> {
    const current = ++generation
    listController?.abort('superseded')
    const controller = new AbortController()
    listController = controller
    listLoading.value = true
    listError.value = null
    try {
      const page = await net.list(query(append ? nextCursor.value : null), controller.signal)
      if (current !== generation) return null
      const ids = page.items.map((sub) => sub.subscription_id)
      for (const sub of page.items) upsert(sub, false)
      order.value = append
        ? [...order.value, ...ids.filter((id) => !order.value.includes(id))]
        : ids
      nextCursor.value = page.next_cursor ?? null
      listLoaded.value = true
      return eventCursor(page)
    } catch (err) {
      if (current === generation && !(err instanceof AbortError)) listError.value = err
      return null
    } finally {
      if (current === generation) {
        listLoading.value = false
        listController = null
      }
    }
  }

  function setFilters(patch: Partial<ListFilters>): Promise<number | null> {
    Object.assign(filters, patch)
    return loadList()
  }

  /** 读一个订阅；同一个正在读时读完再读一次。404 从缓存移走并返回 null，其他错误抛出 */
  function refresh(id: string): Promise<SubscriptionView | null> {
    const running = refreshing.get(id)
    if (running) {
      refreshAgain.add(id)
      return running
    }
    const task = (async () => {
      try {
        return upsert(await net.get(id))
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) {
          forget(id)
          return null
        }
        throw err
      } finally {
        refreshing.delete(id)
        if (refreshAgain.delete(id)) void refresh(id).catch(warnRefresh(id))
      }
    })()
    refreshing.set(id, task)
    return task
  }

  function forget(id: string): void {
    delete byId.value[id]
    order.value = order.value.filter((x) => x !== id)
  }

  /** 只补读列表上的、打开着详情的，和落在已加载范围里、还没见过的 */
  function queueRefetch(id: string): void {
    const shown = order.value.includes(id) || watched.has(id)
    if (!shown && !(listLoaded.value && !(id in byId.value) && withinLoaded(id))) return
    refetchIds.add(id)
    flushTimer ??= setTimeout(flushRefetch, REFETCH_FLUSH_MS)
  }

  /** 预读名称（批量运行结果里列表没加载到的订阅）：没缓存的才读，走补读队列 */
  function prefetch(ids: readonly string[]): void {
    for (const id of ids) if (!(id in byId.value)) refetchIds.add(id)
    if (refetchIds.size > 0) flushTimer ??= setTimeout(flushRefetch, REFETCH_FLUSH_MS)
  }

  function flushRefetch(): void {
    flushTimer = null
    const ids = [...refetchIds].slice(0, MAX_DETAIL_FETCH)
    for (const id of ids) {
      refetchIds.delete(id)
      void refresh(id).catch(warnRefresh(id))
    }
    if (refetchIds.size > 0) flushTimer = setTimeout(flushRefetch, REFETCH_FLUSH_MS)
  }

  function bump(id: string): void {
    changes[id] = (changes[id] ?? 0) + 1
  }

  // ---- 事件 ----

  function onEvents(events: MediaEvent[]): void {
    for (const event of events) {
      const id = typeof event.subscription_id === 'string' ? event.subscription_id : null
      if (!id) continue
      if (event.event_type === 'subscription.updated') applySubscriptionEvent(event, id)
      else applyJobEvent(event, id)
    }
  }

  function applySubscriptionEvent(event: MediaEvent, id: string): void {
    const payload = event.payload ?? {}
    if (typeof payload.revision !== 'number') {
      // 一轮运行结束：进度、上次结果、下次运行都变了
      bump(id)
      queueRefetch(id)
      return
    }
    if (!gate.accept(id, payload.revision)) return
    const known = byId.value[id]
    if (known) {
      const state = payload.state
      const lifecycle =
        typeof state === 'string' && LIFECYCLES.has(state) ? (state as Lifecycle) : known.lifecycle
      place({ ...known, lifecycle, revision: payload.revision })
    }
    queueRefetch(id)
  }

  function applyJobEvent(event: MediaEvent, id: string): void {
    const payload = event.payload ?? {}
    const jobId = typeof event.job_id === 'string' ? event.job_id : null
    if (!jobId || !jobGate.accept(jobId, payload.revision)) return
    const finished = event.event_type === 'job.finished'
    if (payload.kind === RUN_KIND) {
      const known = byId.value[id]
      const state = typeof payload.state === 'string' ? payload.state : null
      const latest = known?.latest_job_id === jobId || event.event_type === 'job.created'
      if (known && state && latest) {
        byId.value[id] = { ...known, latest_job_id: jobId, latest_job_state: state }
      }
      // 新的一轮、结束了，或者不是已知的最新一轮：补读，拿上次运行、进度和真正的最新一轮
      if (event.event_type === 'job.created' || finished || !latest) queueRefetch(id)
    }
    if (finished) bump(id)
  }

  /** 游标过期：重读列表第一页和打开着的详情，返回新游标 */
  async function resync(): Promise<number | null> {
    const ids = [...watched]
    const [cursor] = await Promise.all([
      listLoaded.value ? loadList() : probeCursor(),
      ...ids.map((id) => refresh(id).catch(warnRefresh(id))),
    ])
    for (const id of ids) bump(id)
    return cursor
  }

  /** 事件流连不上时，只盯当前任务还没结束的订阅 */
  function onDegraded(degraded: boolean): void {
    if (degraded && pollTimer === null) {
      pollTimer = setInterval(pollActive, DEGRADED_POLL_MS)
    } else if (!degraded && pollTimer !== null) {
      clearInterval(pollTimer)
      pollTimer = null
    }
  }

  function pollActive(): void {
    const active = Object.values(byId.value).filter(
      (sub) => sub.latest_job_state && !isTerminal(sub.latest_job_state),
    )
    for (const sub of active.slice(0, MAX_DETAIL_FETCH)) queueRefetch(sub.subscription_id)
  }

  /** 没有列表时拿事件游标：读一页列表（列表响应带 event_cursor） */
  async function probeCursor(): Promise<number | null> {
    try {
      return eventCursor(await net.list({ limit: 1 }))
    } catch (err) {
      if (!(err instanceof AbortError))
        console.warn('[subscriptions] 没拿到事件游标，事件流从当前位置开始：', err)
      return null
    }
  }

  function streamIdle(): boolean {
    return stream.state.status === 'idle' || stream.state.status === 'stopped'
  }

  function startStream(cursor: number | null): void {
    if (offs.length > 0) stream.start(cursor)
  }

  // ---- 进出页面 ----

  /** 订阅页（列表、详情）挂上时调用；同步调用，先订阅事件 */
  function enter(): void {
    consumers += 1
    if (stopTimer !== null) {
      clearTimeout(stopTimer)
      stopTimer = null
    }
    if (offs.length === 0) {
      offs.push(
        stream.subscribe({ types: EVENT_TYPES }, onEvents),
        stream.onResync(resync),
        stream.onDegraded(onDegraded),
      )
    }
  }

  /** 订阅页卸下时调用；最后一个离开 2 秒后才退订 */
  function leave(): void {
    consumers = Math.max(0, consumers - 1)
    if (consumers > 0 || stopTimer !== null) return
    stopTimer = setTimeout(teardown, STOP_GRACE_MS)
  }

  function teardown(): void {
    stopTimer = null
    for (const off of offs.splice(0)) off()
    onDegraded(false)
    if (flushTimer !== null) clearTimeout(flushTimer)
    flushTimer = null
    refetchIds.clear()
    watched.clear()
    stream.stopIfUnused()
  }

  /** 列表页：读第一页，再从列表给的游标开事件流（已经开着就不重开） */
  async function startList(): Promise<void> {
    const cursor = await loadList()
    if (!listError.value) startStream(cursor)
  }

  /** 详情页：事件流没开时先拿游标再读订阅，保证读完之后的变化都收得到 */
  async function openDetail(id: string): Promise<SubscriptionView | null> {
    watched.add(id)
    const cursor = streamIdle() ? await probeCursor() : undefined
    const sub = await refresh(id)
    if (cursor !== undefined) startStream(cursor)
    return sub
  }

  function closeDetail(id: string): void {
    watched.delete(id)
  }

  // ---- 写 ----

  async function sendTracked<T>(key: string, fresh: WriteIntent<T>): Promise<T> {
    const previous = intents.get(key) as WriteIntent<T> | undefined
    const intent = previous?.state === 'unknown' ? reviseIntent(previous, fresh.body) : fresh
    intents.set(key, intent)
    try {
      return await net.send(intent)
    } catch (err) {
      cooldownFromError(key, err)
      throw err
    } finally {
      if (intent.state !== 'unknown') intents.delete(key)
    }
  }

  /** 单个订阅的动作；版本冲突时先重读，页面拿到的错误照旧 */
  async function act<T>(action: string, sub: SubRef, fresh: WriteIntent<T>): Promise<T> {
    try {
      return await sendTracked(subKey(action, sub.subscription_id), fresh)
    } catch (err) {
      if (err instanceof ApiError && err.code === 'REVISION_CONFLICT') {
        await refresh(sub.subscription_id).catch(warnRefresh(sub.subscription_id))
      }
      throw err
    }
  }

  /** 后端只回了新版本号（自选来源的改动等）：先记下版本，再补读其余字段 */
  function applyRevision(id: string, revision: number): void {
    const known = byId.value[id]
    if (known && gate.accept(id, revision)) place({ ...known, revision })
    queueRefetch(id)
  }

  /** 回执里的任务就是这个订阅的最新一轮（立即运行、重找都是 subscription.run） */
  function applyRunReceipt(id: string, receipt: ReceiptView): void {
    const known = byId.value[id]
    if (known && jobGate.accept(receipt.job_id, receipt.revision)) {
      byId.value[id] = { ...known, latest_job_id: receipt.job_id, latest_job_state: receipt.state }
    }
    queueRefetch(id)
  }

  const title = (sub: SubscriptionView) => subscriptionTitle(sub)

  /** 新建（重复的回 409 SUBSCRIPTION_EXISTS；和已归档的一样时后端会恢复那一个）；带了第一轮就记成当前任务 */
  async function create(
    body: SubscriptionCreateBody,
    workTitle: string,
  ): Promise<SubscriptionCreateResult> {
    const result = await sendTracked(subKey('create', 'new'), net.createIntent(body, workTitle))
    const sub = upsert(result.subscription)
    if (result.initial_job) applyRunReceipt(sub.subscription_id, result.initial_job)
    return result
  }

  async function run(sub: SubscriptionView): Promise<ReceiptView> {
    const receipt = await act('run', sub, net.runIntent(sub, title(sub)))
    applyRunReceipt(sub.subscription_id, receipt)
    return receipt
  }

  const lifecycleAction =
    (action: 'pause' | 'resume' | 'archive') =>
    async (sub: SubscriptionView): Promise<SubscriptionView> => {
      const make = { pause: net.pauseIntent, resume: net.resumeIntent, archive: net.archiveIntent }
      return upsert(await act(action, sub, make[action](sub, title(sub))))
    }

  async function patch(
    sub: SubscriptionView,
    changesToSave: Omit<SubscriptionPatch, 'expected_revision'>,
  ): Promise<SubscriptionView> {
    return upsert(await act('patch', sub, net.patchIntent(sub, changesToSave, title(sub))))
  }

  async function refind(sub: SubscriptionView, scope: RefetchScope | null): Promise<ReceiptView> {
    const receipt = await act('refetch', sub, net.refetchIntent(sub, scope, title(sub)))
    applyRunReceipt(sub.subscription_id, receipt)
    return receipt
  }

  function search(sub: SubscriptionView): Promise<JobReceipt> {
    return act('search', sub, net.searchIntent(sub, title(sub)))
  }

  async function batch(
    action: BatchAction,
    subs: readonly SubscriptionView[],
  ): Promise<BatchEditResult['items']> {
    if (subs.length === 0) return []
    if (subs.length > BATCH_LIMIT) throw new Error(`一次最多批量处理 ${BATCH_LIMIT} 个订阅`)
    const ids = subs.map((s) => s.subscription_id).join(',')
    const result = await sendTracked(subKey(`batch-${action}`, ids), net.batchIntent(action, subs))
    for (const item of result.items) {
      if (item.status !== 'updated') continue
      const known = byId.value[item.subscription_id]
      if (known && gate.accept(item.subscription_id, item.revision)) {
        place({ ...known, lifecycle: BATCH_LIFECYCLE[action], revision: item.revision })
      }
      queueRefetch(item.subscription_id)
    }
    return result.items
  }

  /** 运行全部启用的订阅；回执里的 job_id 就是批次 ID */
  function runAll(): Promise<ReceiptView> {
    return sendTracked(subKey('batch-run', 'all_active'), net.batchRunIntent())
  }

  async function addSource(
    sub: SubscriptionView,
    source: SourceInput,
  ): Promise<ManualSourceChange> {
    const change = await act('source-add', sub, net.addSourceIntent(sub, source, title(sub)))
    applyRevision(sub.subscription_id, change.revision)
    return change
  }

  async function patchSource(
    sub: SubscriptionView,
    sourceId: string,
    changesToSave: SourceChanges,
  ): Promise<ManualSourceChange> {
    const fresh = net.patchSourceIntent(sub, sourceId, changesToSave, title(sub))
    const change = await act(`source-patch:${sourceId}`, sub, fresh)
    applyRevision(sub.subscription_id, change.revision)
    return change
  }

  async function deleteSource(
    sub: SubscriptionView,
    sourceId: string,
  ): Promise<ManualSourceChange> {
    const fresh = net.deleteSourceIntent(sub, sourceId, title(sub))
    const change = await act(`source-delete:${sourceId}`, sub, fresh)
    applyRevision(sub.subscription_id, change.revision)
    return change
  }

  function revalidateSource(sub: SubscriptionView, sourceId: string): Promise<ReceiptView> {
    const fresh = net.revalidateSourceIntent(sub, sourceId, title(sub))
    return act(`source-revalidate:${sourceId}`, sub, fresh)
  }

  function previewCleanup(
    sub: SubscriptionView,
    options: { cloud?: boolean | null; strm?: boolean | null },
  ): Promise<CleanupPreview> {
    return act('cleanup-preview', sub, net.cleanupPreviewIntent(sub, options, title(sub)))
  }

  function confirmCleanup(
    sub: SubscriptionView,
    preview: Pick<CleanupPreview, 'preview_id' | 'digest'>,
  ): Promise<ReceiptView> {
    return act('cleanup-confirm', sub, net.cleanupConfirmIntent(sub, preview, title(sub)))
  }

  function intentFor(action: string, id: string): WriteIntent | undefined {
    return intents.get(subKey(action, id))
  }

  /** 用户核对过结果未知的操作：页头的待核对列表也一起清掉 */
  function dismissIntent(action: string, id: string): void {
    const key = subKey(action, id)
    const intent = intents.get(key)
    if (!intent) return
    forgetPending(intent.key)
    intents.delete(key)
  }

  return {
    filters,
    list,
    hasMore: computed(() => nextCursor.value !== null),
    listLoading,
    listLoaded,
    listError,
    streamState: stream.state,
    find: (id: string): SubscriptionView | undefined => byId.value[id],
    changeTick: (id: string): number => changes[id] ?? 0,
    enter,
    leave,
    startList,
    loadList,
    loadMore,
    setFilters,
    openDetail,
    closeDetail,
    refresh,
    prefetch,
    create,
    run,
    pause: lifecycleAction('pause'),
    resume: lifecycleAction('resume'),
    archive: lifecycleAction('archive'),
    patch,
    refind,
    search,
    batch,
    runAll,
    addSource,
    patchSource,
    deleteSource,
    revalidateSource,
    previewCleanup,
    confirmCleanup,
    intentFor,
    dismissIntent,
  }
})

function eventCursor(page: SubscriptionPage): number | null {
  const cursor: unknown = page.event_cursor
  return typeof cursor === 'number' && Number.isFinite(cursor) ? cursor : null
}

function warnRefresh(id: string) {
  return (err: unknown): null => {
    if (!(err instanceof AbortError))
      console.warn(`[subscriptions] 订阅 ${id} 没读到，先按已知的显示：`, err)
    return null
  }
}
