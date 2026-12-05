// features/tasks/store.ts —— 任务中心调度台的数据（设计文档 4.4、6.1）
//
// - 媒体任务：/jobs 按状态分别读（B6 之前 state 只收一个值），排队和延后用 view=queue / delayed，
//   另按状态补读排队中和等待重试的（暂停领取时 view=queue 是空的）。
//   之后靠事件流按 revision 合并；状态变了或任务结束再补读详情，拿到新的 actions、result、effects。
// - 秒传、去重：/task-center/{engine} 第一页；/ws 有推送时防抖重读。
// - 调度条：/health；queue.updated 直接更新暂停状态，任务状态变化后防抖重读。
//   执行中的上限是 /config 里的同时执行数，整表重读时一起读。
// - 事件流降级（连续三次连不上）时，每 2 秒补读一次进行中的任务，恢复后停。
import { defineStore } from 'pinia'
import { computed, reactive, ref } from 'vue'
import { AbortError, ApiError } from '@/api/errors'
import { cooldownFromError } from '@/api/media/cooldown'
import { useMediaEvents, type MediaEvent } from '@/api/media/events'
import { forgetPending, reviseIntent, type WriteIntent } from '@/api/media/request'
import { RevisionGate } from '@/api/media/revision'
import { useMediaSystemApi, type QueuePatch } from '@/api/media/system'
import { useWebSocket } from '@/composables/useWebSocket'
import { isTerminal, jobLane, jobState, jobTitle } from '@/features/media/jobPresentation'
import type {
  DeliveryReceipt,
  DeliveryView,
  HealthView,
  JobPage,
  JobView,
  QueueView,
  ReceiptView,
  TaskCenterDedupTask,
  TaskCenterRapidTask,
} from '@/types/media'
import { useTasksApi, type JobsQuery, type ZombieCleanupResult } from './api'
import { QUEUE_INTENT, writeKey } from './writeKeys'

export type ExternalEngine = 'rapid' | 'dedup'
export type ExternalTask = TaskCenterRapidTask | TaskCenterDedupTask
export type JobAction = 'cancel' | 'retry' | 'resume' | 'priority'

/** 「进行中」和「需要处理」各自要查的状态；各用逗号分隔的多个状态合成一次请求（B6） */
const ACTIVE_STATES: readonly string[] = [
  'running',
  'waiting_external',
  'reconciling',
  'cancel_requested',
]
const ATTENTION_STATES: readonly string[] = ['waiting_review', 'failed', 'partial_success']
/**
 * view=queue 只给此刻能领取的（和领取用同一个条件）：暂停领取时是空的，扫描名额占满时也不含排着的扫描。
 * 排队区另外按状态读一次，这些任务照样看得到、能取消和改优先级；延后的仍按可执行时间分出去。
 */
const QUEUED_STATES: readonly string[] = ['queued', 'waiting_retry']
const LANE_LIMIT = 50
/**
 * 「需要处理」三种状态共用一页、按创建时间倒序，72 小时窗口又只能在前端筛；失败会越积越多，
 * 用后端允许的最大页，免得待人工确认的任务被一堆更新的失败挤出这一页。
 */
const ATTENTION_LIMIT = 200
const BOARD_QUERIES: readonly JobsQuery[] = [
  { view: 'created', state: ACTIVE_STATES.join(','), limit: LANE_LIMIT },
  { view: 'created', state: ATTENTION_STATES.join(','), limit: ATTENTION_LIMIT },
  { view: 'queue', limit: LANE_LIMIT },
  { view: 'delayed', limit: LANE_LIMIT },
  { view: 'created', state: QUEUED_STATES.join(','), limit: LANE_LIMIT },
]
export const ENGINE_LIMIT = 20
/** 失败、部分完成超过 72 小时就只留在历史里，不再占「需要处理」 */
export const ATTENTION_WINDOW_MS = 72 * 3600_000
const JOB_EVENTS: ReadonlySet<string> = new Set(['job.created', 'job.updated', 'job.finished'])
const JOB_ACTIONS: ReadonlySet<string> = new Set<JobAction>([
  'cancel',
  'retry',
  'resume',
  'priority',
])
const EVENT_TYPES = [...JOB_EVENTS, 'queue.updated']
/** 补读详情攒 300 毫秒一起发；一批超过 20 个（例如批量任务一下建了几十个子任务）就改成重读整个调度台 */
const REFETCH_FLUSH_MS = 300
const MAX_DETAIL_FETCH = 20

const ENGINE_DEBOUNCE_MS = 1_000
/** 有任务进出排队、或排队中的改了优先级：攒 1 秒重读一次排队视图，queue_position 只是读列表那一刻的值 */
const QUEUE_REFRESH_MS = 1_000
const HEALTH_DEBOUNCE_MS = 2_000
const DEGRADED_POLL_MS = 2_000
/** 延后任务到点、失败满 72 小时都按这个时钟判断 */
const CLOCK_TICK_MS = 30_000
export { QUEUE_INTENT, writeKey } from './writeKeys'
const RAPID_CHANNEL = 'rapid.tasks'
const DEDUP_CHANNEL_PREFIX = 'dedup.scan.'

interface EngineState<T> {
  /** null：还没读到 */
  available: boolean | null
  items: T[]
  error: unknown
}

type Sender = <T>(intent: WriteIntent<T>) => Promise<T>

export const useTasksStore = defineStore('tasks', () => {
  const net = useTasksApi()
  const system = useMediaSystemApi()
  const stream = useMediaEvents()
  const ws = useWebSocket()

  const jobs = ref<Record<string, JobView>>({})
  const health = ref<HealthView | null>(null)
  const healthError = ref<unknown>(null)
  /** 任务设置里的同时执行数（worker_concurrency）；调度条执行中的上限，没读到为 null */
  const capacity = ref<number | null>(null)
  const loads = ref(0)
  const loaded = ref(false)
  const error = ref<unknown>(null)
  const clock = ref(Date.now())
  /** 收到 job.finished 就加一；历史表据此刷新第一页 */
  const finishedTick = ref(0)
  const rapidState = reactive<EngineState<TaskCenterRapidTask>>(emptyEngine())
  const dedupState = reactive<EngineState<TaskCenterDedupTask>>(emptyEngine())
  /** 结果还不确定的写请求，按「动作:对象」记；再点同一个动作沿用同一个幂等键 */
  const intents = reactive(new Map<string, WriteIntent>())

  const gate = new RevisionGate()
  /** 每次放进调度台记一个序号；整表替换时保留读列表期间由事件补进来的任务 */
  const touched = new Map<string, number>()
  let touchSeq = 0
  const refetchIds = new Set<string>()
  const refreshing = new Map<string, Promise<void>>()
  const refreshAgain = new Set<string>()
  const pending = new Map<string, ReturnType<typeof setTimeout>>()
  const offs: Array<() => void> = []
  const dedupChannels = new Map<string, () => void>()
  let clockTimer: ReturnType<typeof setInterval> | null = null
  let pollTimer: ReturnType<typeof setInterval> | null = null
  let subscribed = false

  const board = computed(() => {
    const attention: JobView[] = []
    const running: JobView[] = []
    const queued: JobView[] = []
    const delayed: JobView[] = []
    const now = clock.value
    for (const job of Object.values(jobs.value)) {
      const lane = jobLane(job)
      if (lane === 'attention' && !expired(job, now)) attention.push(job)
      else if (lane === 'running') running.push(job)
      else if (lane === 'queued' && scheduledLater(job, now)) delayed.push(job)
      else if (lane === 'queued') queued.push(job)
    }
    return {
      attention: attention.sort(newestFirst),
      running: running.sort(startedFirst),
      queued: queued.sort(queueOrder),
      delayed: delayed.sort(availableFirst),
    }
  })

  const lanes = computed(() => ({
    attention: board.value.attention,
    // 秒传、去重失败了能重试的，和媒体任务一样 72 小时内留在「需要处理」；新近的排前面
    attentionExternal: [...dedupState.items, ...rapidState.items]
      .filter((task) => task.actions.retry && !task.actions.cancel)
      .filter((task) => clock.value - externalTime(task) <= ATTENTION_WINDOW_MS)
      .sort((a, b) => externalTime(b) - externalTime(a)) as ExternalTask[],
    running: board.value.running,
    rapid: rapidState.items.filter((task) => task.actions.cancel),
    dedup: dedupState.items.filter((task) => task.actions.cancel),
  }))

  /** 放进调度台；完成和已取消的任务不留（历史表另外分页读） */
  function place(job: JobView): void {
    const before = jobs.value[job.job_id]
    if (jobLane(job) === 'done') delete jobs.value[job.job_id]
    else jobs.value[job.job_id] = job
    touched.set(job.job_id, ++touchSeq)
    if (before) settle(before, job)
  }

  /**
   * 调度台上的任务换了状态：防抖重读调度信息，结束了通知历史表；进出排队、排队中改了优先级就重读排队。
   * 不管新状态来自事件、回执还是补读的详情都走这里：回执和详情先把版本记下，之后同一版本的事件会被挡掉。
   */
  function settle(before: JobView, after: JobView): void {
    if (after.state !== before.state) {
      later('health', HEALTH_DEBOUNCE_MS, () => void loadHealth())
      if (isTerminal(after.state) && !isTerminal(before.state)) finishedTick.value += 1
    }
    if (movesQueue(before, after)) refreshQueueSoon()
  }

  /** 列表或详情读到的版本；比已知的旧就不用（事件可能先到，任务也可能已经结束移走） */
  function upsert(job: JobView): void {
    const seen = gate.peek(job.job_id)
    if (seen !== undefined && seen > job.revision) return
    gate.set(job.job_id, job.revision)
    place(job)
  }

  /** 整表替换：列表里有、但事件已经带来更新版本的，用调度台上的；读列表期间补进来的也留着 */
  function replaceBoard(items: JobView[], since: number): void {
    const previous = jobs.value
    const next: Record<string, JobView> = {}
    for (const [id, job] of Object.entries(previous)) {
      if ((touched.get(id) ?? 0) > since) next[id] = job
    }
    jobs.value = next
    for (const job of items) {
      const known = previous[job.job_id]
      if (known && known.revision > job.revision) jobs.value[job.job_id] = known
      else upsert(job)
    }
    for (const id of [...touched.keys()]) if (!(id in jobs.value)) touched.delete(id)
  }

  /** 读整个调度台，返回列表里最小的 event_cursor（拿不到为 null）；失败记进 error，页面给「重试」 */
  async function loadBoard(): Promise<number | null> {
    const since = touchSeq
    // 整表重读里已经有排队视图，排着的「只重读排队」就不用再发了
    cancelLater('queue')
    loads.value += 1
    clock.value = Date.now()
    const side = Promise.all([
      loadHealth(),
      loadCapacity(),
      loadEngine('rapid'),
      loadEngine('dedup'),
    ])
    try {
      const pages = await Promise.all(BOARD_QUERIES.map((query) => net.jobs(query)))
      replaceBoard(
        pages.flatMap((p) => p.items),
        since,
      )
      error.value = null
      loaded.value = true
      return minCursor(pages)
    } catch (err) {
      if (!(err instanceof AbortError)) error.value = err
      return null
    } finally {
      await side
      loads.value -= 1
    }
  }

  async function loadHealth(): Promise<void> {
    try {
      health.value = await system.health()
      healthError.value = null
    } catch (err) {
      if (!(err instanceof AbortError)) healthError.value = err
    }
  }

  /** 设置页改了同时执行数，回到调度台时整表重读会带上新值；读不到就沿用上次读到的 */
  async function loadCapacity(): Promise<void> {
    try {
      const value = (await system.config()).values.worker_concurrency
      capacity.value = Number.isInteger(value) && value > 0 ? value : null
    } catch (err) {
      if (!(err instanceof AbortError))
        console.warn('[tasks] 任务设置没读到，调度条的执行中先按上次读到的上限写：', err)
    }
  }

  async function loadEngine(engine: ExternalEngine): Promise<void> {
    try {
      if (engine === 'rapid') {
        applyEngine(rapidState, await net.enginePage('rapid', { limit: ENGINE_LIMIT }))
      } else {
        applyEngine(dedupState, await net.enginePage('dedup', { limit: ENGINE_LIMIT }))
      }
    } catch (err) {
      if (!(err instanceof AbortError)) (engine === 'rapid' ? rapidState : dedupState).error = err
    }
    if (engine === 'dedup') syncDedupChannels()
  }

  /** 去重扫描的推送按任务分频道：只订阅进行中的扫描，结束了就退订 */
  function syncDedupChannels(): void {
    if (!subscribed) return
    const active = new Set(dedupState.items.filter((t) => t.actions.cancel).map((t) => t.task_id))
    for (const [id, off] of dedupChannels) {
      if (active.has(id)) continue
      off()
      dedupChannels.delete(id)
    }
    for (const id of active) {
      if (dedupChannels.has(id)) continue
      const off = ws.subscribe(`${DEDUP_CHANNEL_PREFIX}${id}`, () =>
        later('dedup', ENGINE_DEBOUNCE_MS, () => void loadEngine('dedup')),
      )
      dedupChannels.set(id, off)
    }
  }

  /** 同名的只排一次，到点执行一次；连续推送不会把执行一直往后推 */
  function later(name: string, ms: number, run: () => void): void {
    if (pending.has(name)) return
    const timer = setTimeout(() => {
      pending.delete(name)
      run()
    }, ms)
    pending.set(name, timer)
  }

  function cancelLater(name: string): void {
    const timer = pending.get(name)
    if (timer === undefined) return
    clearTimeout(timer)
    pending.delete(name)
  }

  function onEvents(events: MediaEvent[]): void {
    let changed = false
    for (const event of events) {
      if (event.event_type === 'queue.updated') applyQueue(event.payload)
      else if (event.job_id && JOB_EVENTS.has(event.event_type))
        changed = applyJobEvent(event, event.job_id) || changed
    }
    if (changed) later('health', HEALTH_DEBOUNCE_MS, () => void loadHealth())
  }

  /** 事件只带部分字段（state、progress、priority、revision）；返回这条事件有没有改任务状态 */
  function applyJobEvent(event: MediaEvent, id: string): boolean {
    const payload = event.payload ?? {}
    if (!gate.accept(id, payload.revision)) return false
    const state = typeof payload.state === 'string' ? payload.state : null
    const known = jobs.value[id]
    if (!known) {
      // 调度台上的任务结束由 place 通知历史表；不在调度台上的看事件类型
      if (event.event_type === 'job.finished') finishedTick.value += 1
      // 没在调度台上、又已经完成的任务不用补读
      if (state === null || jobState(state).lane !== 'done') queueRefetch(id)
      if (state !== null && jobState(state).lane === 'queued') refreshQueueSoon()
      return true
    }
    const next: JobView = { ...known, state: state ?? known.state }
    if (typeof payload.revision === 'number') next.revision = payload.revision
    if ('progress' in payload) next.progress = (payload.progress ?? null) as JobView['progress']
    if (typeof payload.priority === 'number') next.priority = payload.priority
    if (typeof event.created_at === 'string') next.updated_at = event.created_at
    place(next)
    const stateChanged = next.state !== known.state || event.event_type === 'job.finished'
    if (stateChanged) queueRefetch(id)
    return stateChanged
  }

  function refreshQueueSoon(): void {
    later('queue', QUEUE_REFRESH_MS, () => void loadQueue())
  }

  /** 只重读排队视图，更新各任务的 queue_position；读不到就先按上次的位置显示 */
  async function loadQueue(): Promise<void> {
    try {
      const page = await net.jobs({ limit: LANE_LIMIT, view: 'queue' })
      for (const job of page.items) upsert(job)
    } catch (err) {
      if (!(err instanceof AbortError))
        console.warn('[tasks] 排队列表没读到，排队位置先按上次读到的显示：', err)
    }
  }

  function applyQueue(payload: Record<string, unknown> | undefined): void {
    const current = health.value
    const revision = payload?.revision
    if (!current || typeof revision !== 'number' || revision <= current.queue_revision) return
    health.value = {
      ...current,
      queue_paused: payload?.queue_paused === true,
      scheduler_paused: payload?.scheduler_paused === true,
      queue_revision: revision,
    }
  }

  function queueRefetch(id: string): void {
    refetchIds.add(id)
    later('refetch', REFETCH_FLUSH_MS, flushRefetch)
  }

  function flushRefetch(): void {
    const ids = [...refetchIds]
    refetchIds.clear()
    if (ids.length > MAX_DETAIL_FETCH) void loadBoard()
    else for (const id of ids) void refreshJob(id)
  }

  /** 补读一个任务的详情；同一个任务正在读时，读完再读一次 */
  function refreshJob(id: string): Promise<void> {
    const running = refreshing.get(id)
    if (running) {
      refreshAgain.add(id)
      return running
    }
    const task = (async () => {
      try {
        upsert(await net.job(id))
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) delete jobs.value[id]
        else if (!(err instanceof AbortError))
          console.warn(`[tasks] 任务 ${id} 的详情没读到，先按事件里的状态显示：`, err)
      } finally {
        refreshing.delete(id)
        if (refreshAgain.delete(id)) void refreshJob(id)
      }
    })()
    refreshing.set(id, task)
    return task
  }

  function intentFor(action: string, id: string): WriteIntent | undefined {
    return intents.get(`${action}:${id}`)
  }

  /** 用同一个请求（同一个键和请求体）再发一次结果未知的操作；后端会返回第一次的结果 */
  async function resendIntent(action: string, id: string): Promise<unknown> {
    const key = `${action}:${id}`
    const intent = intents.get(key)
    if (intent?.state !== 'unknown') throw new Error('这个操作没有结果未知的请求可以重发')
    const result = await sendTracked(key, intent, action === 'queue' ? system.send : net.send)
    const engine = action.split(':')[0]
    if (action === 'queue') await loadHealth()
    else if (engine === 'rapid' || engine === 'dedup') await loadEngine(engine)
    else if (JOB_ACTIONS.has(action)) {
      applyReceipt(id, result as ReceiptView)
      if (jobs.value[id]) await refreshJob(id)
    }
    return result
  }

  /** 用户核对过结果未知的操作：页头的待核对列表也一起清掉，下次点就是新的意图 */
  function dismissIntent(action: string, id: string): void {
    const key = `${action}:${id}`
    const intent = intents.get(key)
    if (!intent) return
    forgetPending(intent.key)
    intents.delete(key)
  }

  /** 上次结果未知时沿用原意图（请求体没变就是同一个键）；结果确定以后不再沿用 */
  async function sendTracked<T>(key: string, fresh: WriteIntent<T>, send: Sender): Promise<T> {
    const previous = intents.get(key) as WriteIntent<T> | undefined
    const intent = previous?.state === 'unknown' ? reviseIntent(previous, fresh.body) : fresh
    intents.set(key, intent)
    try {
      return await send(intent)
    } catch (err) {
      cooldownFromError(key, err)
      throw err
    } finally {
      if (intent.state !== 'unknown') intents.delete(key)
    }
  }

  /** 先按回执更新状态，再补读详情拿新的 actions；失败时也补读，让界面显示服务端的真实状态 */
  async function jobAction(
    action: JobAction,
    job: JobView,
    fresh: WriteIntent<ReceiptView>,
  ): Promise<ReceiptView> {
    try {
      const receipt = await sendTracked(writeKey.job(action, job.job_id), fresh, net.send)
      applyReceipt(job.job_id, receipt)
      await refreshJob(job.job_id)
      // 任务不在调度台上时（例如从历史里打开再重试）place 看不到状态变化，这里补一次
      later('health', HEALTH_DEBOUNCE_MS, () => void loadHealth())
      return receipt
    } catch (err) {
      if (!(err instanceof AbortError)) void refreshJob(job.job_id)
      throw err
    }
  }

  function applyReceipt(id: string, receipt: ReceiptView): void {
    const known = jobs.value[id]
    if (!known || receipt.job_id !== id || !gate.accept(id, receipt.revision)) return
    place({ ...known, state: receipt.state, revision: receipt.revision })
  }

  const cancel = (job: JobView) => jobAction('cancel', job, net.cancelIntent(job, jobTitle(job)))
  const retry = (job: JobView) => jobAction('retry', job, net.retryIntent(job, jobTitle(job)))
  const resume = (
    job: JobView,
    reason: string,
    analysisRef?: { analysis_id: string; revision: number },
  ) => jobAction('resume', job, net.resumeIntent(job, jobTitle(job), reason, analysisRef))
  const setPriority = (job: JobView, priority: number) =>
    jobAction('priority', job, net.priorityIntent(job, jobTitle(job), priority))

  /** 秒传、去重任务的动作交给各自引擎；做完重读该引擎第一页 */
  async function externalAction(
    engine: ExternalEngine,
    task: ExternalTask,
    action: 'cancel' | 'retry',
  ): Promise<unknown> {
    const title = `${engine === 'rapid' ? '秒传' : '去重扫描'} ${task.task_id}`
    const fresh = net.externalIntent(engine, task.task_id, action, task.version, title)
    try {
      return await sendTracked(writeKey.external(engine, action, task.task_id), fresh, net.send)
    } finally {
      await loadEngine(engine)
    }
  }

  /** 暂停 / 恢复领取和定时；版本用 /health 的 queue_revision */
  async function setQueue(patch: QueuePatch): Promise<QueueView> {
    const current = health.value
    if (!current) throw new Error('调度信息还没读到，稍后再试')
    const fresh = system.queueIntent(current.queue_revision, patch, queueDescription(patch))
    try {
      return await sendTracked(QUEUE_INTENT, fresh, system.send)
    } finally {
      await loadHealth()
    }
  }

  /** 重发一条刷新或通知投递，版本用回执自己的 revision；所属任务在调度台上就补读 */
  async function retryDelivery(
    delivery: Pick<DeliveryView, 'event_id' | 'revision'> & { job_id?: string | null },
    title: string,
  ): Promise<DeliveryReceipt> {
    const fresh = net.deliveryRetryIntent(delivery, title)
    const receipt = await sendTracked(writeKey.delivery(delivery.event_id), fresh, net.send)
    if (delivery.job_id && jobs.value[delivery.job_id]) await refreshJob(delivery.job_id)
    return receipt
  }

  async function cleanupZombies(staleMinutes: number): Promise<ZombieCleanupResult> {
    const fresh = net.cleanupZombiesIntent(staleMinutes)
    const result = await sendTracked(writeKey.cleanup(staleMinutes), fresh, net.send)
    await loadBoard()
    return result
  }

  /** 事件流连不上时只盯进行中的任务（设计 4.4）；待人工确认和排队的不轮询 */
  function onDegraded(degraded: boolean): void {
    if (degraded && pollTimer === null) {
      pollTimer = setInterval(() => {
        for (const job of Object.values(jobs.value)) {
          if (ACTIVE_STATES.includes(job.state)) void refreshJob(job.job_id)
        }
      }, DEGRADED_POLL_MS)
    } else if (!degraded && pollTimer !== null) {
      clearInterval(pollTimer)
      pollTimer = null
    }
  }

  function subscribe(): void {
    subscribed = true
    offs.push(
      stream.subscribe({ types: EVENT_TYPES }, onEvents),
      stream.onResync(loadBoard),
      stream.onDegraded(onDegraded),
      ws.subscribe(RAPID_CHANNEL, () =>
        later('rapid', ENGINE_DEBOUNCE_MS, () => void loadEngine('rapid')),
      ),
    )
    clockTimer = setInterval(() => (clock.value = Date.now()), CLOCK_TICK_MS)
  }

  /**
   * 进入任务中心时调用：先订阅（读列表期间的事件靠 revision 去重），再读调度台，
   * 最后从列表给的游标开始事件流。读失败时不开事件流，再调一次就是重试。
   */
  async function start(): Promise<void> {
    if (!subscribed) subscribe()
    const cursor = await loadBoard()
    if (error.value || !subscribed) return
    stream.start(cursor)
  }

  /** 离开任务中心时调用：退订、停掉定时器和事件流（P0 只有任务中心用事件流） */
  function stop(): void {
    subscribed = false
    for (const off of offs.splice(0)) off()
    for (const off of dedupChannels.values()) off()
    dedupChannels.clear()
    for (const timer of pending.values()) clearTimeout(timer)
    pending.clear()
    refetchIds.clear()
    if (clockTimer !== null) clearInterval(clockTimer)
    if (pollTimer !== null) clearInterval(pollTimer)
    clockTimer = null
    pollTimer = null
    stream.stop()
  }

  return {
    health,
    healthError,
    capacity,
    loading: computed(() => loads.value > 0),
    loaded,
    error,
    finishedTick,
    /** 调度台的时钟（每 30 秒走一次）；卡片上的「N 分钟前」都按它算，免得各算各的 */
    now: computed(() => clock.value),
    lanes,
    queued: computed(() => board.value.queued),
    delayed: computed(() => board.value.delayed),
    rapid: computed(() => rapidState.items),
    dedup: computed(() => dedupState.items),
    engines: { rapid: rapidState, dedup: dedupState },
    streamState: stream.state,
    start,
    stop,
    loadBoard,
    refreshJob,
    findJob: (id: string): JobView | undefined => jobs.value[id],
    intentFor,
    resendIntent,
    dismissIntent,
    cancel,
    retry,
    resume,
    setPriority,
    externalAction,
    setQueue,
    retryDelivery,
    cleanupZombies,
  }
})

function emptyEngine() {
  return { available: null, items: [], error: null }
}

function applyEngine<T>(
  state: EngineState<T>,
  page: { available: true; items: T[] } | { available: false },
): void {
  state.available = page.available
  state.items = page.available ? page.items : []
  state.error = null
}

/**
 * B2：列表响应带 event_cursor（读列表前的最大 event_id）；取最小的，保证每个列表之后的事件都收得到。
 * 合同里是必填，但 B2 之前的后端不给，运行时仍按可能缺失处理。
 */
function minCursor(pages: JobPage[]): number | null {
  const cursors = pages
    .map((p): unknown => p.event_cursor)
    .filter((c): c is number => typeof c === 'number' && Number.isFinite(c))
  return cursors.length > 0 ? Math.min(...cursors) : null
}

/** 进出排队，或排队中的任务改了优先级，别的任务的排队位置都会变 */
function movesQueue(before: JobView, after: JobView): boolean {
  const was = jobLane(before) === 'queued'
  const is = jobLane(after) === 'queued'
  return was !== is || (is && before.priority !== after.priority)
}

function queueDescription(patch: QueuePatch): string {
  if (patch.paused !== undefined) return patch.paused ? '暂停领取新任务' : '恢复领取新任务'
  return patch.scheduler_paused ? '暂停定时任务' : '恢复定时任务'
}

function ts(value: string | null | undefined): number {
  const parsed = Date.parse(value ?? '')
  return Number.isNaN(parsed) ? 0 : parsed
}

/** 秒传按最后更新时间；去重扫描没有更新时间，按结束、开始、创建时间里有的那个 */
function externalTime(task: TaskCenterRapidTask | TaskCenterDedupTask): number {
  if (task.engine === 'rapid') return ts(task.updated_at)
  return ts(task.completed_at ?? task.started_at ?? task.created_at)
}

/**
 * 延后：后端把可执行时间排在最后一次更新之后（等待重试、临时错误后的下一次读取），而且还没到点。
 * 刚建、刚重试的任务可执行时间等于更新时间，不算延后：调度台的时钟 30 秒才走一次，后端时钟也可能
 * 比浏览器快几秒，只比「可执行时间晚于现在」会把它们放进延后，等时钟走过去才挪回排队。
 */
function scheduledLater(job: JobView, now: number): boolean {
  const available = ts(job.available_at)
  return available > now && available > ts(job.updated_at)
}

/** 已结束的失败、部分完成超过 72 小时就只留在历史里；时间读不出来时宁可留着 */
function expired(job: JobView, now: number): boolean {
  if (!isTerminal(job.state)) return false
  const at = Date.parse(job.finished_at ?? job.updated_at)
  return Number.isFinite(at) && now - at > ATTENTION_WINDOW_MS
}

const newestFirst = (a: JobView, b: JobView) => ts(b.updated_at) - ts(a.updated_at)
const startedFirst = (a: JobView, b: JobView) =>
  ts(a.started_at ?? a.created_at) - ts(b.started_at ?? b.created_at)
/** 和后端 view=queue 的顺序一致：优先级高的先，同优先级先建的先 */
const queueOrder = (a: JobView, b: JobView) =>
  b.priority - a.priority || ts(a.created_at) - ts(b.created_at) || a.job_id.localeCompare(b.job_id)
const availableFirst = (a: JobView, b: JobView) => ts(a.available_at) - ts(b.available_at)
