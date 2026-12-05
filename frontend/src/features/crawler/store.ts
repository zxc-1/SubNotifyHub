// features/crawler/store.ts —— admin_crawler 全局状态
// 分区：wall（海报墙 + 过滤 + 分页 + 详情）/ tasks（列表 + 选择 + 搜索 + 状态过滤）/ dash（趋势数据）。

import { defineStore } from 'pinia'
import { computed, reactive, ref } from 'vue'
import { useAppStore } from '@/stores/app'
import { AbortError, ApiError, TimeoutError } from '@/api/errors'
import { useWebSocket, type WSEvent } from '@/composables/useWebSocket'
import { useToast } from '@/composables/useToast'
import {
  DEFAULT_SEARCH_PROVIDERS,
  normalizeSearchProviders,
  type SearchProvider,
} from './searchProviders'
import type { WallRouteState } from './wallQuery'
import {
  useCrawlerApi,
  type CrawlerMeta,
  type CrawlerSettings,
  type DashRange,
  type DashboardData,
  type ExternalMeta,
  type ImportApplyResult,
  type ImportJob,
  type ImportPreview,
  type ImportPreviewOptions,
  type LiveRun,
  type Poster,
  type PosterDetail,
  type SectionStockItem,
  type Task,
} from './api'

// 补全竖封后 cover 代理 URL 不变但内容已换（代理带 immutable 缓存头），浏览器会用旧横图。
// 仅当补全返回竖封（meta.coverUrl）且 cover 是本地代理路径时，追加基于 fetchedAt 的稳定
// cache-bust 参数强制重取；幂等替换已有 query，不给站外原图或空 cover 加参数。
function bustedCover(cover: string | undefined, meta: ExternalMeta | null): string {
  const url = String(cover ?? '')
  if (!meta || !String(meta.coverUrl ?? '').trim()) return url
  if (!url.startsWith('/admin/crawler/api/')) return url
  const base = url.split('?')[0]
  const token = String(meta.fetchedAt ?? '').trim() || String(meta.status ?? 'fresh')
  return `${base}?v=${encodeURIComponent(token)}`
}

interface WallState {
  // 仅当前页（服务端分页，翻页/筛选重新拉取）。
  posters: Poster[]
  // 当前筛选条件下的全库命中数，供计算总页数。
  total: number
  // 全库 DISTINCT 板块（服务端派生，非配置硬编码），供板块筛选下拉使用。
  sections: string[]
  // 全库（所有来源）板块库存，只用于给板块 rail 排序。
  sectionStock: SectionStockItem[]
  filters: {
    time: 'all' | '24h' | '7d'
    query: string
    emby: 'all' | 'in' | 'out'
    section: string
  }
  page: number
  pageSize: number
  loading: boolean
  error: string | null
  detail: PosterDetail | null
  // 详情是从墙上哪张海报打开的：detail.id 可能换成同番号的最优版本，前后切换按这个定位
  detailAnchorId: Poster['id'] | null
  detailOpen: boolean
  detailLoading: boolean
}

interface TasksState {
  items: Task[]
  selected: Set<string>
  search: string
  filterStatus: '' | 'paused' | 'failed' | 'running' | 'healthy'
  editingId: string | null
  page: number
  pageSize: number
  loading: boolean
  error: string | null
}

interface DashState {
  range: DashRange
  data: DashboardData | null
  // range=day 的数据：24 小时入库与节律钟固定用它，不随趋势档位变化。
  day: DashboardData | null
  dbSource: string
  dbStock: SectionStockItem[]
  loading: boolean
  error: string | null
  // 正在跑的 run：整份仪表盘和轻量轮询（/task-dash/live）都会更新它
  live: LiveRun | null
  // 后端排队等着跑的手动运行个数（只有轻量轮询带回来）
  queued: number
}

function describeError(err: unknown): string {
  const record = typeof err === 'object' && err !== null ? (err as Record<string, unknown>) : null
  const rawMessage = err instanceof Error ? err.message : String(err)
  const code = typeof record?.code === 'string' ? record.code.trim() : ''
  const friendlyByCode: Record<string, string> = {
    NO_DELIVERABLE_CANDIDATE: '当前条目及同番号候选没有可投递磁力',
    INVALID_CANDIDATE: '所选候选无效或缺少磁力，请重新选择',
    INVALID_DELIVERY_TARGET: '未配置可用的投递目标',
    MISSING_SAVE_PATH: '未配置 CloudDrive2 保存路径',
  }
  const message = friendlyByCode[code] ?? rawMessage
  if (code && code !== rawMessage) return `${message}（${code}）`
  const rawDetails = record?.details
  const detail = typeof rawDetails === 'string' ? rawDetails.trim() : ''
  if (detail && detail !== rawMessage) return `${message}（${detail}）`
  if (rawDetails && typeof rawDetails === 'object') {
    const details = rawDetails as Record<string, unknown>
    const hint = String(details.hint ?? details.group_key ?? details.groupKey ?? '').trim()
    if (hint && hint !== rawMessage) return `${message}（${hint}）`
  }
  return message
}
function isAbort(err: unknown): boolean {
  return err instanceof AbortError
}
// 接口偶尔给出非数组（旧后端 / 兜底 mock 返回 {}），一律按空列表处理，避免下游 reduce/sort 抛错。
function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : []
}

// 导入向导状态机（与旧 CrawlerImportModal 完全一致的状态集）。
type ImportStatus =
  | 'idle'
  | 'previewing'
  | 'previewReady'
  | 'previewBlocked'
  | 'previewError'
  | 'submitting'
  | 'polling'
  | 'done'
  | 'applyError'

type ImportPollMode = 'preview' | 'apply'

interface ImportStoreState {
  status: ImportStatus
  preview: ImportPreview | null
  job: ImportJob | null
  errorMessage: string
  uploadLoaded: number
  uploadTotal: number | null
  applyRetryable: boolean
  pollRetrying: boolean
  // 计时（可观测性）：apply 提交(submitting)记 startedAt；进终态记 endedAt。dock 据此显示已用时。
  startedAt: number | null
  endedAt: number | null
  // apply 成功结果快照：终态 dock 展示新增/更新/跳过统计，不随 job 载荷清空。
  applyResult: ImportApplyResult | null
}

// Crawler 任务状态变更频道（与后端 core/websocket/channels.py 的 CRAWLER_TASKS 对齐）
const CRAWLER_TASKS_CHANNEL = 'crawler.tasks'
const CRAWLER_TASKS_DEGRADED_REFRESH_MS = 5_000
// 立即运行发出后多久先查一次「正在抓取」；run 状态推送、立即运行的结果、轮询停止三处刷新的合并窗口
const RUN_DASH_KICK_MS = 1_500
const RUN_REFRESH_MERGE_MS = 300
// 批量运行同时在路上的请求数：每个请求要等后端跑完才返回，占着一个连接
const BULK_RUN_CONCURRENCY = 2

/** 同时触发的多次调用合并：进行中时再调用只记一笔，跑完补跑一次（拿最新）；同一时刻最多一个在跑 */
function coalesced(run: () => Promise<void>): () => Promise<void> {
  let inflight: Promise<void> | null = null
  let again = false
  return () => {
    if (inflight) {
      again = true
      return inflight
    }
    inflight = (async () => {
      try {
        do {
          again = false
          await run()
        } while (again)
      } finally {
        inflight = null
      }
    })()
    return inflight
  }
}

/** 挡住立即运行的那一轮只在等重试时（PLAN_RUN_BUSY 带回的 details）：几个页面在等、这次提前了几个、最早的还要等几秒 */
export interface BusyRetry {
  jobs: number
  expedited: number
  inS: number
}

/** 立即运行的结果：running=true 表示没等到这一轮跑完，抓取仍在后台进行或排队；
 *  stranded=true 表示这一轮没跑完、也没有后台 worker 接着跑，剩下的要等采集服务运行；busy / busyManual / retry 见 runTask */
export interface RunTaskResult {
  ok: boolean
  got?: number
  detail?: string
  running?: boolean
  stranded?: boolean
  busy?: boolean
  busyManual?: boolean
  retry?: BusyRetry
}

function busyRetryOf(err: ApiError): BusyRetry | undefined {
  const d = (err.details ?? {}) as {
    retry_jobs?: unknown
    expedited_jobs?: unknown
    retry_in_s?: unknown
  }
  const jobs = Number(d.retry_jobs ?? 0)
  if (!Number.isFinite(jobs) || jobs <= 0) return undefined
  return { jobs, expedited: Number(d.expedited_jobs ?? 0) || 0, inS: Math.max(0, Number(d.retry_in_s ?? 0) || 0) }
}

/** PLAN_RUN_BUSY 的 details.trigger 是 manual：挡住这次的是上一次立即运行（剩下的作业还在后台抓），不是定时抓取 */
function busyByRunNow(err: ApiError): boolean {
  return (err.details as { trigger?: unknown } | undefined)?.trigger === 'manual'
}

export const useCrawlerStore = defineStore('crawler', () => {
  const api = useCrawlerApi()
  const appStore = useAppStore()
  const ws = useWebSocket()
  const toast = useToast()

  const ready = ref(false)
  const meta = ref<CrawlerMeta>({ sources: [], sections_by_source: {} })
  const settings = ref<CrawlerSettings | null>(null)
  // settings 是否已成功加载：未加载/失败回退默认 provider；加载后按存值（含空数组=显式清空）。
  const settingsLoaded = ref(false)

  // 外部搜索 provider：单一来源。未加载 → 默认；已加载 → normalize 后存值（空数组隐藏搜索块）。
  const searchProviders = computed<SearchProvider[]>(() => {
    if (!settingsLoaded.value) return [...DEFAULT_SEARCH_PROVIDERS]
    return normalizeSearchProviders(settings.value?.searchProviders)
  })

  // 把已保存/已加载的 settings 应用到 store，让已打开的详情页立即用新 provider。
  function applySettings(saved: CrawlerSettings | null): void {
    settings.value = saved
    settingsLoaded.value = true
  }

  async function loadSettings(): Promise<void> {
    try {
      applySettings(await api.settings.load())
    } catch (err) {
      // 加载失败保持未加载态，searchProviders 回退默认。
      if (!isAbort(err)) console.warn('loadSettings failed:', err)
    }
  }

  // 字段感知 patch 保存：成功后立即 applySettings(saved)，失败保留旧 settings。
  async function saveSettingsPatch(
    patch: Partial<CrawlerSettings>,
  ): Promise<{ ok: boolean; detail?: string }> {
    try {
      const saved = await api.settings.save(patch as CrawlerSettings)
      applySettings(saved)
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  let _wsOff: (() => void) | null = null
  let _wsDegradedOff: (() => void) | null = null
  let _degradedTaskRefreshTimer: ReturnType<typeof setInterval> | null = null
  let _runRefreshTimer: ReturnType<typeof setTimeout> | null = null
  // 合并窗口里是否有一处要拉整份仪表盘（run 结束才要；开始 / 超时只看「正在抓取」）
  let _runRefreshFull = false
  // 结束推送按到达顺序编号，记下每个任务最近一次的编号：立即运行据此判断请求路上这个任务的结束推送
  // 到没到（到了就已经拉过整份仪表盘），见 runTask。离开页面不清：编号只增不减，清了前后反而对不上
  let _endPushSeq = 0
  const _planEndPush = new Map<string, number>()
  // 「正在抓取」看到有 run 的次数，和最近一次整份仪表盘发出时的次数（没拉成功记 -1），
  // 见 refreshAfterLivePollStops
  let _liveSightings = 0
  let _fullLoadCovers = -1
  let _liveKickTimer: ReturnType<typeof setTimeout> | null = null
  let _degradedTaskRefreshRunning = false
  // 离开页面（dispose）时加一：之前发出、之后才回来的请求据此不再重新订阅推送
  let _pageEpoch = 0

  const wall = reactive<WallState>({
    posters: [],
    total: 0,
    sections: [],
    sectionStock: [],
    filters: { time: 'all', query: '', emby: 'all', section: '' },
    page: 1,
    // 1400 宽 7 列正好 4 行
    pageSize: 28,
    loading: false,
    error: null,
    detail: null,
    detailAnchorId: null,
    detailOpen: false,
    detailLoading: false,
  })

  const tasks = reactive<TasksState>({
    items: [],
    selected: new Set(),
    search: '',
    filterStatus: '',
    editingId: null,
    page: 1,
    // 卡片网格 3 列（窄屏 2/1 列）的整数倍
    pageSize: 24,
    loading: false,
    error: null,
  })

  const dash = reactive<DashState>({
    range: 'month',
    data: null,
    day: null,
    dbSource: 'sehuatang',
    dbStock: [],
    loading: false,
    error: null,
    live: null,
    queued: 0,
  })

  // ----- wall -----

  // 服务端分页：wall.posters 只存“当前页”，全部筛选（q/section/emby/time）与翻页
  // 都走服务端（见 loadPosters）。墙不再一次拉一大页做客户端过滤，因此任意板块/条件
  // 都能一直翻页到底，且筛选命中的是全库而非当前页。
  const pagedPosters = computed<Poster[]>(() => wall.posters)
  // 兼容旧模板：filteredPosters 现等价于“当前页”（筛选已服务端化）。
  const filteredPosters = pagedPosters

  const totalPages = computed(() =>
    Math.max(1, Math.ceil(Math.max(0, wall.total) / Math.max(1, wall.pageSize))),
  )

  // 板块筛选项：全库 DISTINCT section（服务端派生，非配置硬编码，也非仅当前页）。
  // 后端 /posters/sections 已归一（section→category COALESCE）并去空。拿到全库库存后按库存量降序
  // （最常用的在前），库存里没有的排最后；库存未加载时按中文排序兜底。
  const wallSections = computed<string[]>(() => {
    const rank = new Map(wall.sectionStock.map((it) => [it.name, it.value]))
    return wall.sections.slice().sort((a, b) => {
      const va = rank.get(a)
      const vb = rank.get(b)
      if (va !== undefined && vb !== undefined && va !== vb) return vb - va
      if (va !== undefined && vb === undefined) return -1
      if (va === undefined && vb !== undefined) return 1
      return a.localeCompare(b, 'zh-Hans-CN')
    })
  })

  let detailOpenRequestSeq = 0
  // 请求序号：快速切筛选/防抖搜索会连发多次 loadPosters，只接受最新一次的结果，
  // 避免旧响应后到覆盖新页（竞态）。
  let wallLoadSeq = 0
  let wallListController: AbortController | null = null

  async function loadSections(): Promise<void> {
    try {
      wall.sections = await api.posters.sections()
    } catch (err) {
      if (!isAbort(err)) console.warn('loadSections failed:', err)
    }
  }

  // 全库板块库存只用于板块 rail 排序；后端 home_json 有服务端缓存，前端再缓存 60s。
  async function loadSectionStock(): Promise<void> {
    try {
      wall.sectionStock = asArray<SectionStockItem>(await api.stats.sectionStock('all'))
    } catch (err) {
      if (!isAbort(err)) console.warn('loadSectionStock failed:', err)
    }
  }

  function currentPosterQuery(): {
    offset: number
    limit: number
    q: string
    section: string
    emby: 'all' | 'in' | 'out'
    range: 'all' | '24h' | '7d'
  } {
    return {
      offset: Math.max(0, (wall.page - 1) * wall.pageSize),
      limit: wall.pageSize,
      q: wall.filters.query.trim(),
      section: wall.filters.section,
      emby: wall.filters.emby,
      range: wall.filters.time,
    }
  }

  async function loadPosters(refresh = false): Promise<void> {
    const seq = ++wallLoadSeq
    // 换筛选 / 连续输入时取消上一条，结果也靠 seq 丢弃；这里只是不让后端白查、不占连接
    wallListController?.abort()
    const controller = new AbortController()
    wallListController = controller
    wall.loading = true
    wall.error = null
    try {
      const query = currentPosterQuery()
      const page = refresh
        ? await api.posters.refresh(query)
        : await api.posters.list(query, { signal: controller.signal })
      // 丢弃过期响应：只有最新一次请求才允许写回状态。
      if (seq !== wallLoadSeq) return
      wall.posters = page.items
      wall.total = page.total
      ready.value = true
      appStore.markSynced()
      // 分享链接里的页码可能已经超出总页数（数据变少了）：退到最后一页，别显示空墙
      if (!page.items.length && page.total > 0 && wall.page > totalPages.value) {
        wall.page = totalPages.value
        await loadPosters(refresh)
      }
    } catch (err) {
      if (seq === wallLoadSeq && !isAbort(err)) wall.error = describeError(err)
    } finally {
      if (seq === wallLoadSeq) wall.loading = false
    }
  }

  // 从 URL 还原筛选和页码。只改状态不发请求：首屏由页面统一 load 一次，避免一次打开跑两遍。
  function hydrateWall(state: WallRouteState): void {
    wall.filters.query = state.query
    wall.filters.section = state.section
    wall.filters.time = state.time
    wall.filters.emby = state.emby
    wall.page = state.page
  }

  function setWallFilter<K extends keyof WallState['filters']>(
    key: K,
    value: WallState['filters'][K],
  ): void {
    const changed = wall.filters[key] !== value
    wall.filters[key] = value
    if (!changed) return
    // 任一筛选变更都回到第 1 页并重新向服务端取数（全部筛选服务端化）。
    wall.page = 1
    void loadPosters()
  }

  function setWallPage(p: number): void {
    const next = Math.max(1, Math.min(totalPages.value, p))
    if (next === wall.page) return
    wall.page = next
    // 翻页走服务端：取对应 offset 的一页。
    void loadPosters()
  }

  function detailIndex(): number {
    return wall.posters.findIndex((x) => String(x.id) === String(wall.detailAnchorId))
  }

  function canStepDetail(delta: -1 | 1): boolean {
    const idx = detailIndex()
    if (idx < 0) return false
    const target = idx + delta
    if (target >= 0 && target < wall.posters.length) return true
    return delta < 0 ? wall.page > 1 : wall.page < totalPages.value
  }

  // 详情里前后切换：到当前页头尾时翻页接着看。翻页失败留在原地，错误由 loadPosters 写进 wall.error
  async function stepPosterDetail(delta: -1 | 1): Promise<void> {
    if (!canStepDetail(delta)) return
    const target = detailIndex() + delta
    if (target >= 0 && target < wall.posters.length) {
      await openPosterDetail(wall.posters[target].id)
      return
    }
    wall.page += delta
    await loadPosters()
    if (wall.error || !wall.posters.length) return
    await openPosterDetail(wall.posters[delta > 0 ? 0 : wall.posters.length - 1].id)
  }

  async function openPosterDetail(id: number | string): Promise<void> {
    const requestSeq = ++detailOpenRequestSeq
    wall.detailAnchorId = id
    const local = wall.posters.find((x) => String(x.id) === String(id))
    wall.detail = (local as PosterDetail) ?? null
    wall.detailOpen = true
    wall.detailLoading = true
    try {
      const d = await api.posters.detail(id)
      if (requestSeq !== detailOpenRequestSeq || !wall.detailOpen) return
      wall.detail = d
      const idx = wall.posters.findIndex((x) => String(x.id) === String(id))
      // 卡片还是墙上那篇：详情可能换成同番号的最优版本，id 不跟着改，否则这张卡再点开、前后切换都对不上
      if (idx >= 0) wall.posters[idx] = { ...wall.posters[idx], ...d, id: wall.posters[idx].id }
      void autoRefreshExternalMetaIfNeeded(id, d)
    } catch (err) {
      if (requestSeq === detailOpenRequestSeq && !isAbort(err)) console.warn('openPosterDetail failed:', err)
    } finally {
      if (requestSeq === detailOpenRequestSeq) wall.detailLoading = false
    }
  }

  function closePosterDetail(): void {
    detailOpenRequestSeq += 1
    wall.detailOpen = false
    wall.detailLoading = false
  }

  const autoExternalMetaRefreshInFlight = new Set<string>()

  function shouldAutoRefreshExternalMeta(detail: PosterDetail | null): boolean {
    const number = String(detail?.number ?? '').trim()
    if (!number) return false
    if (!detail?.externalMeta) return true
    const status = String(detail.externalMeta.status ?? '').trim().toLowerCase()
    return status === 'missing' || status === 'failed' || status === 'stale'
  }

  function failedExternalMetaFromError(err: unknown, previous: ExternalMeta | undefined): ExternalMeta {
    return {
      ...previous,
      status: 'failed',
      errorMessage: describeError(err),
    }
  }

  function isSameDetail(id: number | string): boolean {
    return !!wall.detail && String(wall.detail.id) === String(id)
  }

  function isCurrentOpenDetail(id: number | string): boolean {
    return wall.detailOpen && isSameDetail(id)
  }

  function restoreIgnoredRefreshState(id: number | string, previous: ExternalMeta | undefined): void {
    if (!isSameDetail(id)) return
    if (String(wall.detail?.externalMeta?.status ?? '') !== 'refreshing') return
    wall.detail = {
      ...wall.detail!,
      externalMeta: previous ?? { status: 'missing' },
    }
  }

  async function deliverPoster(
    id: number | string,
    selectedArticleId?: number | string,
  ): Promise<{
    ok: boolean
    queued?: boolean
    already?: boolean
    requeued?: boolean
    status?: string
    taskId?: string
    deliverTo?: string
    selectedArticleId?: string
    detail?: string
  }> {
    try {
      const selected = selectedArticleId == null ? '' : String(selectedArticleId).trim()
      const res = await api.posters.deliver(
        id,
        selected
          ? { mode: 'explicit', selected_article_id: selected }
          : { mode: 'auto' },
      )
      const nested =
        res.result && typeof res.result === 'object' ? res.result : ({} as Record<string, unknown>)
      const queued = Boolean(res.queued ?? nested.queued)
      const already = Boolean(res.already ?? nested.already)
      const requeued = Boolean(res.requeued ?? nested.requeued)
      const status = String(res.status ?? nested.status ?? '').trim().toLowerCase()
      const taskId = String(res.task_id ?? nested.task_id ?? '').trim()
      const deliverTo = String(res.provider ?? res.deliver_to ?? nested.provider ?? nested.deliver_to ?? '').trim()
      const selectedResolved = String(
        res.selected_article_id ?? nested.selected_article_id ?? selected,
      ).trim()
      const p = wall.posters.find((x) => String(x.id) === String(id))
      if (p && queued) p.status = 'queued'
      else if (p && already && status === 'success') p.status = 'delivered'
      return {
        ok: true,
        queued,
        already,
        ...(requeued ? { requeued: true } : {}),
        ...(status ? { status } : {}),
        ...(taskId ? { taskId } : {}),
        deliverTo: deliverTo || undefined,
        ...(selectedResolved ? { selectedArticleId: selectedResolved } : {}),
      }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  // 刷新/补全第三方资料：写回详情 externalMeta 与列表项 externalMetaStatus。
  // provider 失败属“刷新结果”（envelope success:true），旧资料仍保留，此处不抛错。
  async function refreshPosterExternalMeta(
    id: number | string,
    options: { force?: boolean; automatic?: boolean } = {},
  ): Promise<{ ok: boolean; detail?: string }> {
    const sameOpenDetail = isCurrentOpenDetail(id)
    const previousExternalMeta = sameOpenDetail ? wall.detail?.externalMeta : undefined
    if (sameOpenDetail) {
      wall.detail = {
        ...wall.detail!,
        // refreshing 态：保留已有字段。ExternalMetaStatus 含 string 且其余字段可选，故无需强断；
        // 首次补全时 externalMeta 原为 undefined，展开得合法 { status } 对象。
        externalMeta: {
          ...previousExternalMeta,
          status: 'refreshing' as const,
          refreshSource: options.automatic ? 'auto' : 'manual',
        },
      }
    }
    try {
      const res = await api.posters.refreshExternalMeta(id, { force: options.force ?? true })
      const meta = res?.externalMeta ?? null
      if (meta && isCurrentOpenDetail(id)) {
        wall.detail = { ...wall.detail!, externalMeta: meta, cover: bustedCover(wall.detail!.cover, meta) }
      } else {
        restoreIgnoredRefreshState(id, previousExternalMeta)
      }
      const idx = wall.posters.findIndex((x) => String(x.id) === String(id))
      if (idx >= 0 && meta?.status) {
        wall.posters[idx] = { ...wall.posters[idx], externalMetaStatus: meta.status }
      }
      return { ok: true }
    } catch (err) {
      if (isCurrentOpenDetail(id)) {
        wall.detail = {
          ...wall.detail!,
          externalMeta: previousExternalMeta ?? failedExternalMetaFromError(err, wall.detail!.externalMeta),
        }
      } else {
        restoreIgnoredRefreshState(id, previousExternalMeta)
      }
      return { ok: false, detail: describeError(err) }
    }
  }

  async function autoRefreshExternalMetaIfNeeded(id: number | string, detail: PosterDetail): Promise<void> {
    const key = String(id)
    if (!shouldAutoRefreshExternalMeta(detail)) return
    if (autoExternalMetaRefreshInFlight.has(key)) return
    autoExternalMetaRefreshInFlight.add(key)
    try {
      await refreshPosterExternalMeta(id, { force: false, automatic: true })
    } finally {
      autoExternalMetaRefreshInFlight.delete(key)
    }
  }

  // ----- tasks -----

  const filteredTasks = computed<Task[]>(() => {
    const q = tasks.search.trim().toLowerCase()
    let list = tasks.items.slice()
    if (tasks.filterStatus) {
      const fs = tasks.filterStatus
      list = list.filter((t) => {
        const s = String(t.healthStatus || t.runStatus || '').toLowerCase()
        if (fs === 'paused') return !t.enabled
        if (fs === 'failed') return t.enabled && s === 'failed'
        if (fs === 'running') return t.enabled && s === 'running'
        if (fs === 'healthy') return t.enabled && ['success', 'ready'].includes(s)
        return true
      })
    }
    if (q) {
      list = list.filter((t) => {
        const hay = [t.name, ...(t.sources ?? []), ...(t.sections ?? []), ...(t.keywords ?? [])]
          .join(' ')
          .toLowerCase()
        return hay.includes(q)
      })
    }
    return list
  })

  // ----- tasks 分页（与海报墙同模式：store 切片，UI 翻页） -----
  const tasksTotalPages = computed(() =>
    Math.max(1, Math.ceil(filteredTasks.value.length / Math.max(1, tasks.pageSize))),
  )

  const pagedTasks = computed<Task[]>(() => {
    const start = (tasks.page - 1) * tasks.pageSize
    return filteredTasks.value.slice(start, start + tasks.pageSize)
  })

  function setTasksPage(p: number): void {
    tasks.page = Math.max(1, Math.min(tasksTotalPages.value, p))
  }

  // 搜索变化回到第一页，避免停在空页（过滤后总数变小）
  function setTasksSearch(q: string): void {
    tasks.search = q
    tasks.page = 1
  }

  // 推送、运行结束、轮询停止都会刷新任务列表：同时触发时合并（见 coalesced），先发的请求
  // 不会晚回来盖掉后发的结果。离开页面前发出、之后才回来的请求不重新订阅推送。
  const loadTasks = coalesced(async () => {
    const epoch = _pageEpoch
    tasks.loading = true
    tasks.error = null
    try {
      tasks.items = await api.tasks.list()
      if (epoch === _pageEpoch) startRealtimeTaskUpdates()
    } catch (err) {
      if (!isAbort(err)) tasks.error = describeError(err)
    } finally {
      tasks.loading = false
    }
  })

  // ============ 实时推送：WebSocket 订阅任务状态变更 ============

  function startRealtimeTaskUpdates(): void {
    // 订阅 WebSocket 频道（幂等：重复调用不会重复订阅）
    if (_wsOff == null) {
      _wsOff = ws.subscribe(CRAWLER_TASKS_CHANNEL, _onTaskWsEvent)
    }
    if (_wsDegradedOff == null) {
      _wsDegradedOff = ws.onDegradedChange((degraded) => {
        if (degraded) startDegradedTaskRefresh(true)
        else stopDegradedTaskRefresh()
      })
    }
    if (ws.state.degraded) startDegradedTaskRefresh()
  }

  // 是否还在跟踪任务状态：任务列表加载成功时订阅推送，离开页面时 dispose 退订。
  // 离开后才跑完的运行（批量运行逐个 await）据此不再刷新，也不会重新订阅。
  function watchingTasks(): boolean {
    return _wsOff != null
  }

  function stopRealtimeTaskUpdates(): void {
    if (_wsOff != null) {
      _wsOff()
      _wsOff = null
    }
    if (_wsDegradedOff != null) {
      _wsDegradedOff()
      _wsDegradedOff = null
    }
    if (_runRefreshTimer != null) {
      clearTimeout(_runRefreshTimer)
      _runRefreshTimer = null
    }
    _runRefreshFull = false
    if (_liveKickTimer != null) {
      clearTimeout(_liveKickTimer)
      _liveKickTimer = null
    }
    stopDegradedTaskRefresh()
  }

  async function refreshTasksForDegradedWs(): Promise<void> {
    if (_degradedTaskRefreshRunning) return
    _degradedTaskRefreshRunning = true
    try {
      await loadTasks()
    } finally {
      _degradedTaskRefreshRunning = false
    }
  }

  function startDegradedTaskRefresh(immediate = false): void {
    if (immediate) void refreshTasksForDegradedWs()
    if (_degradedTaskRefreshTimer != null) return
    _degradedTaskRefreshTimer = setInterval(() => {
      void refreshTasksForDegradedWs()
    }, CRAWLER_TASKS_DEGRADED_REFRESH_MS)
  }

  function stopDegradedTaskRefresh(): void {
    if (_degradedTaskRefreshTimer != null) {
      clearInterval(_degradedTaskRefreshTimer)
      _degradedTaskRefreshTimer = null
    }
  }

  // run 开始 / 结束的推送、立即运行的结果、轮询停止都要刷新：放进同一个合并窗口，窗口里有一处
  // 要整份仪表盘就拉整份，否则只查「正在抓取」。整份仪表盘要按入库表重算（41 万行），只在 run
  // 结束时拉；开始时入库量、节律、板块都没变。
  function scheduleRunRefresh(full: boolean): void {
    if (full) _runRefreshFull = true
    if (_runRefreshTimer != null) clearTimeout(_runRefreshTimer)
    _runRefreshTimer = setTimeout(() => {
      _runRefreshTimer = null
      const wantFull = _runRefreshFull
      _runRefreshFull = false
      void loadTasks()
      if (wantFull) void loadDashboard()
      else void loadLiveRun()
    }, RUN_REFRESH_MERGE_MS)
  }

  function _onTaskWsEvent(evt: WSEvent): void {
    // 推送的是一次 run 的状态（crawler/websocket_wiring.py：id 是 run_id，另带 plan_id / status /
    // summary），不是完整任务，不能按 id 合并进任务列表；收到后重新拉取。
    // status 是 running 表示刚开始，其余（success / failed）表示跑完。
    const run = evt.data?.task as { plan_id?: unknown; status?: unknown } | null | undefined
    if (run == null) return
    const ended = run.status !== 'running'
    if (ended && run.plan_id != null) _planEndPush.set(String(run.plan_id), ++_endPushSeq)
    scheduleRunRefresh(ended)
  }

  async function loadMeta(): Promise<void> {
    try {
      meta.value = await api.meta()
    } catch (err) {
      if (!isAbort(err)) console.warn('loadMeta failed:', err)
    }
  }

  async function toggleTask(
    id: string,
    enabled: boolean,
  ): Promise<{ ok: boolean; detail?: string }> {
    try {
      await api.tasks.toggle(id, enabled)
      const t = tasks.items.find((x) => x.id === id)
      if (t) t.enabled = enabled
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  // 立即运行：后端跑完立即执行这一段才返回，同一进程里的手动运行按到达顺序排队逐个跑。
  // running=true 表示没等到这一轮跑完：超时 / 切页取消，或返回时剩下的作业还在后台 worker 手里（run_status=running）；
  // 没有 worker 接着跑时另带 stranded=true。
  // busy=true 表示该计划还有一轮在抓（定时的，或上一次立即运行，后者带 busyManual），后端没有再起一个 run（同样算还在后台抓）；
  // 那一轮只在等重试时后端把重试提前了，retry 带回几个页面、多久后重试。
  async function runTask(id: string): Promise<RunTaskResult> {
    pendingRuns.add(id)
    // 不等结果先查一次「正在抓取」，及时出现（不依赖 WebSocket 推送）；同时点多个只查一次
    if (_liveKickTimer == null) {
      _liveKickTimer = setTimeout(() => {
        _liveKickTimer = null
        if (watchingTasks()) void loadLiveRun()
      }, RUN_DASH_KICK_MS)
    }
    // 后端先发结束推送，再等跑完通知（TG）发完、查完任务卡才返回结果，通知慢时结果晚出合并窗口：
    // 记下发出前这个任务最近一次结束推送的编号，结果回来时变了说明推送已经拉过整份仪表盘
    const endPushBefore = _planEndPush.get(id)
    try {
      const r = await api.tasks.run(id)
      if (r.task) {
        const idx = tasks.items.findIndex((x) => x.id === id)
        if (idx >= 0) tasks.items[idx] = { ...tasks.items[idx], ...r.task }
      }
      // 这一轮还没跑完（got 只是到现在的入库数）：不报完成，先刷新任务卡和「正在抓取」，跑完时结束推送再拉整份
      if (r.run_status === 'running') {
        if (watchingTasks()) scheduleRunRefresh(false)
        return r.workers_active === false ? { ok: true, running: true, stranded: true } : { ok: true, running: true }
      }
      // 请求路上没收到这个任务的结束推送（推送丢了 / 降级 / 晚到）时这里拉；紧跟着到的推送并进同一个合并窗口
      if (watchingTasks() && _planEndPush.get(id) === endPushBefore) scheduleRunRefresh(true)
      return { ok: true, got: r.got }
    } catch (err) {
      // 取消只来自切路由（main.ts 的 router.beforeEach），任务页正在卸载，回来时整页重新加载
      if (isAbort(err)) return { ok: true, running: true }
      // 只是没等到结果，抓取多半还在跑或在排队：先刷新任务卡和「正在抓取」，跑完时再拉整份
      if (err instanceof TimeoutError) {
        if (watchingTasks()) scheduleRunRefresh(false)
        return { ok: true, running: true }
      }
      // 「正在抓取」照常由上面的先行查询刷新，定时 run 跑完时推送会更新任务卡
      if (err instanceof ApiError && err.code === 'PLAN_RUN_BUSY') {
        const retry = busyRetryOf(err)
        const busy: RunTaskResult = { ok: true, running: true, busy: true }
        if (busyByRunNow(err)) busy.busyManual = true
        if (retry) busy.retry = retry
        return busy
      }
      return { ok: false, detail: describeError(err) }
    } finally {
      // 超时 / 取消时后端仍会跑完；排队个数以后端的 queued 为准，这里不再挂着
      pendingRuns.delete(id)
    }
  }

  // 批量运行：每个请求要等后端跑完才返回（后端逐个跑），一次全发出去会占满浏览器对同一站点的
  // 连接（HTTP/1.1 下 6 个）：排不上的请求还没发出去就开始计时，超时后被当成「还在后台」其实根本
  // 没提交，页面上别的请求也跟着排队。同时最多 BULK_RUN_CONCURRENCY 个在路上，按顺序逐个补上；
  // 离开页面后照样提交完。勾选的任务一开始都记为已提交；已提交还没结果的不重复提交。
  async function runTasks(ids: string[]): Promise<RunTaskResult[]> {
    const results: RunTaskResult[] = ids.map(() => ({ ok: true, running: true }))
    const todo = ids.flatMap((id, index) => (pendingRuns.has(id) ? [] : [index]))
    for (const index of todo) pendingRuns.add(ids[index])
    let next = 0
    async function worker(): Promise<void> {
      while (next < todo.length) {
        const index = todo[next++]
        results[index] = await runTask(ids[index])
      }
    }
    await Promise.all(Array.from({ length: Math.min(BULK_RUN_CONCURRENCY, todo.length) }, worker))
    return results
  }

  async function deleteTask(id: string): Promise<{ ok: boolean; detail?: string }> {
    try {
      await api.tasks.remove(id)
      tasks.items = tasks.items.filter((x) => x.id !== id)
      tasks.selected.delete(id)
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  async function upsertTask(payload: Task): Promise<{ ok: boolean; detail?: string }> {
    try {
      const saved = await api.tasks.upsert(payload)
      const idx = tasks.items.findIndex((x) => x.id === saved.id)
      if (idx >= 0) tasks.items[idx] = saved
      else tasks.items = [...tasks.items, saved]
      return { ok: true }
    } catch (err) {
      return { ok: false, detail: describeError(err) }
    }
  }

  function toggleTaskSelect(id: string): void {
    if (tasks.selected.has(id)) tasks.selected.delete(id)
    else tasks.selected.add(id)
    tasks.selected = new Set(tasks.selected)
  }

  function clearTaskSelect(): void {
    tasks.selected = new Set()
  }

  function selectAllVisible(): void {
    const ids = new Set(filteredTasks.value.map((t) => t.id))
    tasks.selected = ids
  }

  // ----- dash -----

  // 「正在抓取」只从这里写：看到有 run 时记一次，refreshAfterLivePollStops 据此判断整份仪表盘新不新
  function setLive(live: LiveRun | null): void {
    dash.live = live
    if (live != null) _liveSightings++
  }

  // 趋势用所选档位；24 小时入库与节律钟固定用 range=day。档位不是 day 时并行多拉一份，
  // day 失败只影响那两块，不把趋势卡打成错误态。
  // run 结束（推送 / 立即运行的结果 / 轮询停止）先经 scheduleRunRefresh 合并成一次，已经拉过的
  // 不再重复拉（见 runTask、refreshAfterLivePollStops）；同时触发的其余调用（挂载、刷新、切档位）
  // 也合并（见 coalesced）。
  const loadDashboard = coalesced(async () => {
    dash.loading = true
    dash.error = null
    const range = dash.range
    // 这一份反映的状态截止到发出这一刻：之后才看到有 run 的，它算的可能是跑完前的数
    _fullLoadCovers = _liveSightings
    try {
      const [main, day] = await Promise.allSettled([
        api.dash.get(range),
        range === 'day' ? Promise.resolve(null) : api.dash.get('day'),
      ])
      // 请求在路上时切了档位：旧档位的结果不写，补跑一轮拿新档位的
      if (range !== dash.range) {
        void loadDashboard()
        return
      }
      if (main.status === 'fulfilled') dash.data = main.value
      else if (!isAbort(main.reason)) dash.error = describeError(main.reason)
      if (range === 'day') {
        if (main.status === 'fulfilled') dash.day = main.value
      } else if (day.status === 'fulfilled') {
        dash.day = day.value
      } else if (main.status === 'fulfilled' && !isAbort(day.reason)) {
        console.warn('loadDashboard(range=day) failed:', day.reason)
      }
      // 有一份没拉成功（含取消），页面上那几块还是旧的
      if (main.status !== 'fulfilled' || day.status !== 'fulfilled') _fullLoadCovers = -1
      // 两份仪表盘里的 live_run 是同一时刻的全局快照，优先用总会加载的 day 数据
      const fresh = day.status === 'fulfilled' && day.value ? day.value : main.status === 'fulfilled' ? main.value : null
      if (fresh) setLive(fresh.live_run ?? null)
    } finally {
      dash.loading = false
    }
  })

  // 「正在抓取」轻量轮询：失败（含旧后端没有这个端点）时保留上一次的状态，下次再试
  async function loadLiveRun(): Promise<void> {
    try {
      const r = await api.dash.live()
      setLive(r?.live_run ?? null)
      dash.queued = Math.max(0, Number(r?.queued) || 0)
    } catch (err) {
      if (!isAbort(err)) console.warn('loadLiveRun failed:', err)
    }
  }

  // 任务页「正在抓取」轮询停下（跑完、排队清空、点的运行都有了结果）时调用。最近一次整份仪表盘是
  // 最后一次看到有 run 之后才发出的、也拉成功了（结束推送或立即运行的结果拉的，可能还在路上），
  // 它反映的就是跑完后的状态，不再重复拉；否则（轻量端点先看到跑完、结束推送还没到，或那一份没拉
  // 成功）补拉一次，和随后到的推送并进同一个合并窗口。没订阅推送（任务列表没加载成功）时收不到
  // 结束推送，照旧补一次。
  function refreshAfterLivePollStops(): void {
    if (watchingTasks() && _fullLoadCovers >= _liveSightings) return
    scheduleRunRefresh(true)
  }

  const liveRun = computed<LiveRun | null>(() => dash.live)

  // 已点了「立即运行」、还没拿到结果的任务；后端按到达顺序逐个跑，没轮到的在任务卡上显示排队中
  const pendingRuns = reactive(new Set<string>())

  async function loadDbStock(): Promise<void> {
    try {
      dash.dbStock = asArray<SectionStockItem>(await api.stats.sectionStock(dash.dbSource))
    } catch (err) {
      if (!isAbort(err)) console.warn('loadDbStock failed:', err)
    }
  }

  function setDashRange(range: DashRange): void {
    dash.range = range
    void loadDashboard()
  }

  function setDbSource(source: string): void {
    dash.dbSource = source
    void loadDbStock()
  }

  // ----- import（数据导入向导：状态机 + 后台 job 轮询，单一真源）-----
  // 从 CrawlerImportModal 上移到 store：状态、轮询定时器、preview/apply 双模式、传输抖动重试
  // 全部常驻 store，切页/关 modal 不丢；ImportDock（全局 Teleport）与 modal 共读同一状态。
  // 状态机与旧 modal 完全一致：idle → previewing → previewReady/previewBlocked/previewError
  //   → submitting → polling → done/applyError。

  const IMPORT_POLL_INTERVAL_MS = 1500

  const importState = reactive<ImportStoreState>({
    status: 'idle',
    preview: null,
    job: null,
    errorMessage: '',
    uploadLoaded: 0,
    uploadTotal: null,
    applyRetryable: false,
    pollRetrying: false,
    startedAt: null,
    endedAt: null,
    applyResult: null,
  })

  // 导入弹窗是否打开：弹窗本身在显示进度 / 结果，全局浮岛这时让开，避免遮罩后面再叠一份
  const importModalOpen = ref(false)

  let _importPollTimer: ReturnType<typeof setInterval> | null = null
  let _importPreviewAbort: AbortController | null = null

  // busy：submitting/apply 轮询期；preview 轮询期（job 已建、后台跑分类）也算 busy，避免离开丢 job。
  // preview 上传阶段（job 未建）仍可取消关闭，不算 busy。
  const importBusy = computed(
    () =>
      importState.status === 'submitting' ||
      importState.status === 'polling' ||
      (importState.status === 'previewing' && importState.job !== null),
  )

  // 上传进度百分比：总大小未知时 null（不确定态）。
  const importUploadPct = computed<number | null>(() => {
    if (!importState.uploadTotal || importState.uploadTotal <= 0) return null
    return Math.min(100, Math.round((importState.uploadLoaded / importState.uploadTotal) * 100))
  })

  // job 行进度百分比：total_rows 未知时 null（进度条走不确定动画）。
  const importJobPct = computed<number | null>(() => {
    const j = importState.job
    if (!j || !j.total_rows || j.total_rows <= 0) return null
    return Math.min(100, Math.round((j.progress_rows / j.total_rows) * 100))
  })

  // dock 显隐：进行中（previewing/submitting/polling）即展示；apply 终态（done/applyError）也
  // 保持展示——committing 完成后 dock 直接消失会让人很懵，终态需常驻显示结果+统计，由用户手动收起
  // （dismissImportDock）或重开导入时重置。preview 终态（previewReady/...）归 modal，不进 dock。
  const importActive = computed(
    () =>
      importState.status === 'previewing' ||
      importState.status === 'submitting' ||
      importState.status === 'polling' ||
      importState.status === 'done' ||
      importState.status === 'applyError',
  )

  // 终态收起 dock：用户看完结果后手动关闭浮岛，重置回干净 idle（清计时/结果/job）。
  function dismissImportDock(): void {
    resetImportToIdle()
  }

  function _stopImportPolling(): void {
    if (_importPollTimer) {
      clearInterval(_importPollTimer)
      _importPollTimer = null
    }
  }

  function _abortImportPreview(): void {
    if (_importPreviewAbort) {
      _importPreviewAbort.abort()
      _importPreviewAbort = null
    }
  }

  function resetImportForNewFile(): void {
    _abortImportPreview()
    _stopImportPolling()
    importState.preview = null
    importState.job = null
    importState.errorMessage = ''
    importState.uploadLoaded = 0
    importState.uploadTotal = null
    importState.applyRetryable = false
    importState.pollRetrying = false
    importState.startedAt = null
    importState.endedAt = null
    importState.applyResult = null
  }

  function resetImportToIdle(): void {
    resetImportForNewFile()
    importState.status = 'idle'
  }

  async function startImportPreview(file: File): Promise<void> {
    resetImportForNewFile()
    importState.status = 'previewing'
    // 计时起点：预检（上传+读取+分析）也可能跑数十秒，与 apply 一致显示「已用时」。
    // resetImportForNewFile 已清 startedAt/endedAt，此处只置起点，终态由轮询收尾时冻结。
    importState.startedAt = Date.now()
    const controller = new AbortController()
    _importPreviewAbort = controller
    try {
      const queued = await api.imports.preview(file, {
        signal: controller.signal,
        onProgress: (loaded: number, total: number | null) => {
          importState.uploadLoaded = loaded
          importState.uploadTotal = total
        },
      } as ImportPreviewOptions)
      _importPreviewAbort = null
      importState.job = queued
      importState.pollRetrying = false
      _startImportPolling(queued.job_id, 'preview')
    } catch (err) {
      _importPreviewAbort = null
      if (err instanceof AbortError) return // 用户取消，静默
      importState.errorMessage = err instanceof Error ? err.message : '预检失败'
      importState.status = 'previewError'
    }
  }

  // 提交 apply 并进入轮询。onConfirm 与 retry 共用；不经 canConfirm 门禁，
  // 以便可恢复 applyError 复用同一 import_id 重新提交。
  async function submitImportApply(): Promise<void> {
    if (!importState.preview) return
    importState.status = 'submitting'
    // 此时 job 还是已完成的预检 job，留着会让提交中先显示 100% 再跳回 0%
    importState.job = null
    importState.pollRetrying = false
    // 计时起点：提交即开始，供 dock 显示已用时（committing 是最长阶段，用户需要「还在跑」的确定感）。
    importState.startedAt = Date.now()
    importState.endedAt = null
    importState.applyResult = null
    try {
      const queued = await api.imports.apply({ import_id: importState.preview.import_id, confirm: true })
      importState.job = queued
      importState.status = 'polling'
      _startImportPolling(queued.job_id, 'apply')
    } catch (err) {
      importState.errorMessage = err instanceof Error ? err.message : '提交失败'
      // 建 job 失败按业务错误分层：会话/认证/4xx 合同错误不可复用原 import_id。
      if (err instanceof ApiError) {
        importState.applyRetryable =
          err.status >= 500 && err.code !== 'IMPORT_PREVIEW_EXPIRED' && err.code !== 'IMPORT_JOB_NOT_FOUND'
      } else {
        // 网络/超时可恢复：允许复用 import_id 重试。
        importState.applyRetryable = true
      }
      _finalizeImportApply('error')
    }
  }

  // apply 终态收尾（成功/失败共用）：记 endedAt、快照结果、发全局 toast。
  // 全局 toast 不依赖用户停留在 WallPage——切页后导入完成也要有可见反馈。
  function _finalizeImportApply(outcome: 'done' | 'error'): void {
    importState.endedAt = Date.now()
    if (outcome === 'done') {
      const r = importState.job?.result ?? null
      importState.applyResult = r
      importState.status = 'done'
      const ins = Number(r?.insert_rows ?? 0).toLocaleString('zh-CN')
      const upd = Number(r?.update_rows ?? 0).toLocaleString('zh-CN')
      toast.success(`数据导入完成：新增 ${ins} · 更新 ${upd}`)
    } else {
      importState.status = 'applyError'
      toast.error(`数据导入失败：${importState.errorMessage || '未知错误'}`)
    }
  }

  function retryImport(): void {
    void submitImportApply()
  }

  function _startImportPolling(jobId: string, mode: ImportPollMode): void {
    _stopImportPolling()
    _importPollTimer = setInterval(() => void _importPollOnce(jobId, mode), IMPORT_POLL_INTERVAL_MS)
    void _importPollOnce(jobId, mode)
  }

  async function _importPollOnce(jobId: string, mode: ImportPollMode): Promise<void> {
    try {
      const j = await api.imports.jobStatus(jobId)
      importState.pollRetrying = false
      importState.job = j
      if (j.status === 'succeeded') {
        _stopImportPolling()
        if (mode === 'preview') _onImportPreviewSucceeded(j)
        else _finalizeImportApply('done')
      } else if (j.status === 'failed') {
        _stopImportPolling()
        if (mode === 'preview') {
          importState.errorMessage = j.error?.message ?? '预检失败'
          importState.status = 'previewError'
        } else {
          importState.errorMessage = j.error?.message ?? '导入失败'
          importState.applyRetryable = true
          _finalizeImportApply('error')
        }
      }
    } catch (err) {
      if (mode === 'preview') {
        _onImportPreviewPollError(err)
        return
      }
      _onImportApplyPollError(err)
    }
  }

  function _onImportPreviewSucceeded(j: ImportJob): void {
    const p = j.preview ?? null
    if (p === null) {
      importState.errorMessage = '预检结果缺失，请重新上传'
      importState.status = 'previewError'
      return
    }
    importState.preview = p
    importState.status = p.errors && p.errors.length > 0 ? 'previewBlocked' : 'previewReady'
  }

  // apply 轮询错误分层：只有权威终态信号（会话丢失/401/业务 4xx）才判死；
  // 传输抖动（网络/超时/5xx）一律保持轮询，不按阈值判 applyError。
  // 原因：committing 阶段后端跑一条大 JOIN 写事务 + create_function Python 回调，会长时间
  // 占住 aiosqlite 工作线程/GIL，饿死事件循环数十秒，期间前端轮询必然连续超时——但后端 job
  // 明确 running、在正常写。旧的“连续 5 次失败即 applyError”会把健康导入误判成失败（实测复现），
  // 故传输抖动只提示“正在重试”，等后端恢复响应或返回真正的 status=failed 再定型。
  function _onImportApplyPollError(err: unknown): void {
    if (err instanceof ApiError) {
      if (err.code === 'IMPORT_JOB_NOT_FOUND' || err.code === 'IMPORT_PREVIEW_EXPIRED') {
        _stopImportPolling()
        importState.errorMessage = '导入会话已丢失，请重新上传预检'
        importState.applyRetryable = false
        importState.status = 'applyError'
        return
      }
      if (err.status === 401) {
        _stopImportPolling()
        importState.applyRetryable = false
        importState.status = 'applyError'
        return
      }
      if (err.status < 500) {
        _stopImportPolling()
        importState.errorMessage = err.message
        importState.applyRetryable = false
        importState.status = 'applyError'
        return
      }
    }
    // 传输抖动：无限保持轮询，仅提示重试。后端 job 仍在跑，超时不代表失败。
    importState.pollRetrying = true
  }

  // preview 只读、无写副作用：权威不可恢复错误（会话丢失/401/业务 4xx）回 previewError 重选文件；
  // 传输抖动（网络/超时/5xx）保持轮询——analyzing 阶段同样跑批量分类 SQL、会卡事件循环，
  // 轮询超时不代表预检失败，不按阈值判死，与 apply 一致。
  function _onImportPreviewPollError(err: unknown): void {
    if (err instanceof ApiError) {
      if (err.code === 'IMPORT_JOB_NOT_FOUND' || err.code === 'IMPORT_PREVIEW_EXPIRED' || err.status === 401 || err.status < 500) {
        _stopImportPolling()
        importState.errorMessage = err.status === 401 ? '' : err.message || '预检失败'
        importState.status = 'previewError'
        return
      }
    }
    // 传输抖动：无限保持轮询，仅提示重试。
    importState.pollRetrying = true
  }

  // 关闭 modal：进行中（busy）交给全局 dock 继续，状态不动；非忙态（idle/previewReady/
  // previewBlocked/previewError/done/applyError 或上传中 job 未建）一律重置回干净 idle，
  // 对齐旧 modal 行为——否则常驻 store 会把上次的终态/预检态赖住，下次打开卡在非 idle，
  // 文件选择区块（v-if 只认 idle/previewReady/previewBlocked/previewError）可能整块不渲染，
  // 表现为“点选择文件没反应”。
  function onImportModalClosed(): void {
    if (importBusy.value) return
    resetImportToIdle()
  }

  // 切页返回/刷新后 rehydrate：拉活跃 job，非终态则重建轮询接上进度。
  async function refreshActiveImport(): Promise<void> {
    if (importBusy.value || _importPollTimer !== null) return
    try {
      const r = await api.imports.active()
      if (!r.active || !r.job) return
      const job = r.job
      importState.job = job
      // 刷新后接上的 job：「已用时」从后端记录的开始时间接着走（不晚于现在，防时钟偏差算出负数）
      const started = job.started_at ? Date.parse(job.started_at) : Number.NaN
      importState.startedAt = Number.isFinite(started) ? Math.min(started, Date.now()) : Date.now()
      importState.endedAt = null
      const mode: ImportPollMode = job.kind === 'preview' ? 'preview' : 'apply'
      importState.status = mode === 'preview' ? 'previewing' : 'polling'
      _startImportPolling(job.job_id, mode)
    } catch (err) {
      if (!isAbort(err)) console.warn('refreshActiveImport failed:', err)
    }
  }

  // ----- composite -----

  async function refreshAll(): Promise<void> {
    await Promise.allSettled([
      loadPosters(),
      loadSections(),
      loadTasks(),
      loadMeta(),
      loadDashboard(),
      loadDbStock(),
    ])
  }

  // 顶栏「刷新」：store 常驻，海报墙 / 任务页每次挂载时接上，离开（dispose）时注销。
  // 建 store 时不注册：导入浮岛（App.vue 全局挂载）在每个登录后的页面都会建这个 store，
  // 注册了的话在仪表盘、配置页点「刷新」也会拉海报墙和任务列表，还会订阅任务推送。
  let _offRefresh: (() => void) | null = null
  function bindRefresh(): void {
    if (_offRefresh == null) _offRefresh = appStore.onRefresh(() => void refreshAll())
  }

  function dispose(): void {
    _pageEpoch++
    stopRealtimeTaskUpdates()
    // 注意：不在此停 import 轮询——ImportDock 是全局挂载（App.vue），导入进度须跨页面存活；
    // 离开 WallPage 不应冻结导入。轮询在 job 进终态时自然停止。
    _offRefresh?.()
    _offRefresh = null
  }

  return {
    ready,
    meta,
    settings,
    searchProviders,
    loadSettings,
    saveSettingsPatch,
    applySettings,
    wall,
    tasks,
    dash,
    filteredPosters,
    pagedPosters,
    totalPages,
    wallSections,
    filteredTasks,
    pagedTasks,
    tasksTotalPages,
    setTasksPage,
    setTasksSearch,
    // wall
    loadPosters,
    loadSections,
    loadSectionStock,
    setWallFilter,
    setWallPage,
    hydrateWall,
    canStepDetail,
    stepPosterDetail,
    openPosterDetail,
    closePosterDetail,
    deliverPoster,
    refreshPosterExternalMeta,
    // tasks
    loadTasks,
    loadMeta,
    toggleTask,
    runTask,
    runTasks,
    deleteTask,
    upsertTask,
    toggleTaskSelect,
    clearTaskSelect,
    selectAllVisible,
    // dash
    liveRun,
    pendingRuns,
    loadLiveRun,
    refreshAfterLivePollStops,
    bindRefresh,
    loadDashboard,
    loadDbStock,
    setDashRange,
    setDbSource,
    // import
    importState,
    importModalOpen,
    importBusy,
    importActive,
    importUploadPct,
    importJobPct,
    startImportPreview,
    submitImportApply,
    retryImport,
    resetImportForNewFile,
    resetImportToIdle,
    onImportModalClosed,
    refreshActiveImport,
    dismissImportDock,
    // composite
    refreshAll,
    dispose,
    api,
  }
})
