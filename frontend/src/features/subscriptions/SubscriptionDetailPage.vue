<script setup lang="ts">
// features/subscriptions/SubscriptionDetailPage.vue —— 订阅详情 /admin/subscriptions/:id（设计 6.2）
// 顶部（SubscriptionHero）和动作；标签页：季集（电影是保存情况）、运行记录（点开用任务中心的详情抽屉，地址带 ?job=）、
// 自选来源、搜索预览（发起的搜索任务 ID 放在地址里 ?search=，刷新后还能看到这次的结果）、编辑（归档的没有）。
// 编辑打开过就一直挂着（只是藏起来），切标签草稿不丢；有没保存的修改时离开页面或换订阅先确认，只切标签不问。
// 进页面时订阅事件；订阅类任务结束（store.changeTick 变了）就重读季集和运行记录。
// 写操作：版本冲突时 store 已经重读，提示再点一次；结果未知时显示「用同一个请求再试」；429 按 Retry-After 倒计时。
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useConfirm } from '@/composables/useConfirm'
import ErrorCard from '@/components/ErrorCard.vue'
import EmptyState from '@/components/EmptyState.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import { AbortError, ApiError } from '@/api/errors'
import { cooldownLeft } from '@/api/media/cooldown'
import { describeMediaError } from '@/api/media/errors'
import { WriteOutcomeUnknownError } from '@/api/media/request'
import { useToast } from '@/composables/useToast'
import MediaShell from '@/features/media/components/MediaShell.vue'
import UnknownOutcome from '@/features/media/components/UnknownOutcome.vue'
import { toastReceipt } from '@/features/media/receipt'
import JobDrawer from '@/features/tasks/components/JobDrawer.vue'
import NativeUnavailable from '@/features/tasks/components/NativeUnavailable.vue'
import { useMediaCapabilities } from '@/stores/mediaCapabilities'
import type { CatalogSeasonSummary, ReceiptView, SubscriptionItemView } from '@/types/media'
import { formatDateTime } from '@/utils/format'
import { useSubscriptionsApi } from './api'
import ArchiveDialog from './components/ArchiveDialog.vue'
import EditSubscription from './components/EditSubscription.vue'
import EpisodeMatrix from './components/EpisodeMatrix.vue'
import ManualSources from './components/ManualSources.vue'
import RefetchDialog from './components/RefetchDialog.vue'
import RunHistory from './components/RunHistory.vue'
import SearchPreview from './components/SearchPreview.vue'
import SubscriptionHero from './components/SubscriptionHero.vue'
import { subKey, useSubscriptionsStore } from './store'
import { readSelection } from './selection'
import { cellState } from './subscriptionView'
import { useAccountLabels } from './useAccountLabels'
import './subscriptions.css'

type Tab = 'items' | 'runs' | 'sources' | 'search' | 'edit'
type Action = 'run' | 'pause' | 'resume' | 'search'

const ITEMS_PAGE = 200
/** 季集记录最多读这么多（约 25 页），再多的剧也够 */
const MAX_ITEMS = 5_000
const CLOCK_TICK_MS = 30_000
const ACTION_LABEL: Record<Action, string> = {
  run: '立即运行',
  pause: '暂停',
  resume: '恢复',
  search: '搜索预览',
}
const TABS: readonly Tab[] = ['runs', 'sources', 'search', 'edit']

const caps = useMediaCapabilities()
const store = useSubscriptionsStore()
const api = useSubscriptionsApi()
const route = useRoute()
const router = useRouter()
const toast = useToast()
const { confirm } = useConfirm()

const ready = computed(() => caps.available && caps.feature('subscriptions').available)
const readOnly = computed(() => caps.subscriptionBackend === 'mediahelp')
const id = computed(() => String(route.params.id ?? ''))
const sub = computed(() => store.find(id.value) ?? null)
const state = ref<'loading' | 'ready' | 'missing' | 'error'>('loading')
const loadError = ref<unknown>(null)
const now = ref(Date.now())
const archived = computed(() => sub.value?.lifecycle === 'archived')

const tab = computed<Tab>(() => {
  const value = route.query.tab
  const found = TABS.find((t) => t === value) ?? 'items'
  return found === 'edit' && archived.value ? 'items' : found
})
function setTab(next: Tab): void {
  const query = { ...route.query }
  if (next === 'items') delete query.tab
  else query.tab = next
  void router.replace({ query })
}

// 窄屏上 tab 栏放不下时横向滑（subscriptions.css），当前 tab 要整个露出来（同 MediaShell 的模块 tab）
const tabsRef = ref<HTMLElement | null>(null)
function revealActiveTab(): void {
  const nav = tabsRef.value
  const cur = nav?.querySelector<HTMLElement>('[aria-selected="true"]')
  if (!nav || !cur || nav.scrollWidth <= nav.clientWidth) return
  const n = nav.getBoundingClientRect()
  const c = cur.getBoundingClientRect()
  if (c.right > n.right) nav.scrollLeft += c.right - n.right + 12
  else if (c.left < n.left) nav.scrollLeft -= n.left - c.left + 12
}
watch([tabsRef, tab], revealActiveTab, { flush: 'post' })

const selectedJob = computed(() => {
  const value = route.query.job
  return typeof value === 'string' && value ? value : null
})
const searchJob = computed(() => {
  const value = route.query.search
  return typeof value === 'string' && value ? value : null
})

function openJob(jobId: string): void {
  void router.replace({ query: { ...route.query, job: jobId } })
}
function closeJob(): void {
  const query = { ...route.query }
  delete query.job
  void router.replace({ query })
}

const accountLabel = useAccountLabels()
const bindingLabel = computed(() => {
  const bindingId = sub.value?.target.binding_id
  return typeof bindingId === 'string' && bindingId ? accountLabel(bindingId) : null
})

// ---- 季集记录 ----
const items = ref<SubscriptionItemView[]>([])
const itemsLoaded = ref(false)
const itemsError = ref<unknown>(null)
const catalogSeasons = ref<CatalogSeasonSummary[]>([])
let itemsController: AbortController | null = null
let catalogFor: number | null = null

async function loadItems(subId: string): Promise<void> {
  itemsController?.abort('superseded')
  const controller = new AbortController()
  itemsController = controller
  itemsError.value = null
  try {
    const all: SubscriptionItemView[] = []
    let cursor: string | null = null
    do {
      const page = await api.items(subId, { limit: ITEMS_PAGE, cursor }, controller.signal)
      if (itemsController !== controller) return
      all.push(...page.items)
      cursor = page.next_cursor ?? null
    } while (cursor !== null && all.length < MAX_ITEMS)
    items.value = all
    itemsLoaded.value = true
  } catch (err) {
    if (itemsController === controller && !(err instanceof AbortError)) itemsError.value = err
  } finally {
    if (itemsController === controller) itemsController = null
  }
}

/** TMDB 季列表只用来补全每季的集数，读不到就只按记录画 */
async function loadCatalog(tmdbId: number): Promise<void> {
  if (catalogFor === tmdbId) return
  catalogFor = tmdbId
  try {
    const controller = new AbortController()
    const title = await api.catalogTitle('tv', tmdbId, controller.signal)
    if (catalogFor === tmdbId) catalogSeasons.value = title.seasons ?? []
  } catch (err) {
    if (!(err instanceof AbortError))
      console.warn('[subscriptions] TMDB 季列表没读到，季集矩阵只按已有记录画：', err)
  }
}

const movieCell = computed(() => {
  const item = items.value[0]
  return item ? { ...cellState(item, true), item } : null
})

// ---- 重找 ----
const refetchOpen = ref(false)
/** 可以重找的季：选了哪几季就是哪几季；全部季时取季集记录和 TMDB 季列表里有的（没选特别篇就不带 S00） */
const refetchSeasons = computed(() => {
  const current = sub.value
  if (!current || current.media_type !== 'tv') return []
  const selection = readSelection(current.selection)
  if (selection.mode === 'explicit') return selection.seasons
  const known = new Set<number>(items.value.map((i) => i.season))
  for (const season of catalogSeasons.value) {
    if (Number.isInteger(season.season_number)) known.add(season.season_number as number)
  }
  return [...known].filter((s) => s !== 0 || selection.include_specials).sort((a, b) => a - b)
})
function onRefetched(receipt: ReceiptView): void {
  refetchOpen.value = false
  toastReceipt(toast, '重找', 'run', receipt, openJob)
}
function openJobFromRefetch(jobId: string): void {
  refetchOpen.value = false
  openJob(jobId)
}

// ---- 归档和清理 ----
const archiveOpen = ref(false)
function onArchived(): void {
  toast.success('已归档：不再运行，以后新建同一部作品会恢复它')
}
function onCleaned(receipt: ReceiptView): void {
  toastReceipt(toast, '清理', 'run', receipt, openJob)
}
function openJobFromArchive(jobId: string): void {
  archiveOpen.value = false
  openJob(jobId)
}

// ---- 打开 ----
async function open(subId: string): Promise<void> {
  state.value = 'loading'
  loadError.value = null
  items.value = []
  itemsLoaded.value = false
  catalogSeasons.value = []
  catalogFor = null
  try {
    const found = await store.openDetail(subId)
    if (id.value !== subId) return
    if (!found) {
      state.value = 'missing'
      return
    }
    state.value = 'ready'
    void loadItems(subId)
    if (found.media_type === 'tv') void loadCatalog(found.tmdb_id)
  } catch (err) {
    if (id.value !== subId) return
    loadError.value = err
    state.value = 'error'
  }
}

let entered = false
// 正在跟的订阅 ID 自己记着：切路由时 route 先变、页面后卸载，卸载那一刻 route.params 已经是新页面的了
let watching: string | null = null
function release(): void {
  if (watching !== null) store.closeDetail(watching)
  watching = null
}
watch(
  [ready, id] as const,
  ([ok, next]) => {
    if (watching !== null && watching !== next) release()
    if (!ok || !next) return
    if (!entered) {
      entered = true
      store.enter()
    }
    watching = next
    void open(next)
  },
  { immediate: true },
)

// ---- 编辑 ----
const editOpened = ref(false)
const editDirty = ref(false)
watch(
  [tab, id] as const,
  ([current, nextId], previous) => {
    if (previous && previous[1] !== nextId) {
      editOpened.value = false
      editDirty.value = false
    }
    if (current === 'edit') editOpened.value = true
  },
  { immediate: true },
)
const removeLeaveGuard = router.beforeEach(async (to, from) => {
  // 只改查询参数（切标签、开任务详情）不算离开
  if (!editDirty.value || to.path === from.path) return true
  return confirm({
    title: '有没保存的修改',
    message: '编辑里改的内容还没保存，离开就丢掉了。',
    okText: '丢掉修改，离开',
    cancelText: '留下',
    danger: true,
  })
})
function onBeforeUnload(event: BeforeUnloadEvent): void {
  if (!editDirty.value) return
  event.preventDefault()
  event.returnValue = ''
}
window.addEventListener('beforeunload', onBeforeUnload)

const reloadKey = computed(() => store.changeTick(id.value))
watch(reloadKey, () => {
  if (state.value === 'ready') void loadItems(id.value)
})

// ---- 动作 ----
const busy = ref<Action | null>(null)
const pendingAction = computed<Action | null>(() => {
  for (const action of ['run', 'pause', 'resume', 'search'] as const) {
    if (store.intentFor(action, id.value)?.state === 'unknown') return action
  }
  return null
})
const pendingIntent = computed(() =>
  pendingAction.value ? store.intentFor(pendingAction.value, id.value) : undefined,
)

function cooldown(action: Action): number {
  void now.value
  return cooldownLeft(subKey(action, id.value))
}

async function act(action: Action): Promise<void> {
  const current = sub.value
  if (!current || busy.value) return
  const label = ACTION_LABEL[action]
  busy.value = action
  try {
    if (action === 'run') {
      const receipt: ReceiptView = await store.run(current)
      toastReceipt(toast, label, 'run', receipt, openJob)
    } else if (action === 'search') {
      const receipt = await store.search(current)
      void router.replace({ query: { ...route.query, tab: 'search', search: receipt.job_id } })
    } else if (action === 'pause') {
      await store.pause(current)
      toast.success('已暂停：不再定时运行，进行中的一轮照常跑完')
    } else {
      await store.resume(current)
      toast.success('已恢复：下次按定时运行，不会马上跑')
    }
  } catch (err) {
    if (err instanceof WriteOutcomeUnknownError) toast.warn(`${label}：没收到结果，请核对后再试`)
    else if (err instanceof ApiError && err.code === 'REVISION_CONFLICT')
      toast.warn(`${label}：订阅刚被别处改过，已经刷新，请再点一次`)
    else if (!(err instanceof AbortError))
      toast.error(`${label}失败：${describeMediaError(err).message}`)
  } finally {
    busy.value = null
  }
}

let clock: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  void caps.load()
  clock = setInterval(() => (now.value = Date.now()), CLOCK_TICK_MS)
})
onBeforeUnmount(() => {
  removeLeaveGuard()
  window.removeEventListener('beforeunload', onBeforeUnload)
  itemsController?.abort('closed')
  if (clock !== null) clearInterval(clock)
  release()
  if (entered) store.leave()
})
</script>

<template>
  <main class="m-page subs-detail">
    <div class="m-page-inner">
      <MediaShell />
      <RouterLink to="/admin/subscriptions" class="subs-back">
        <Icon name="chevronLeft" :size="14" />订阅
      </RouterLink>

      <NativeUnavailable v-if="caps.status === 'unavailable'" name="订阅" />
      <LoadingCard v-else-if="!ready || state === 'loading'" message="正在读取订阅…" />
      <EmptyState
        v-else-if="state === 'missing'"
        data-test="missing"
        icon="alert"
        title="订阅不存在"
        description="可能已经被删除，或者地址不对。"
      >
        <RouterLink to="/admin/subscriptions" class="m-btn m-btn-sm m-btn-glass"
          >回订阅列表</RouterLink
        >
      </EmptyState>
      <ErrorCard
        v-else-if="state === 'error'"
        title="订阅没读到"
        :message="describeMediaError(loadError).message"
        :retry="() => void open(id)"
      />
      <template v-else-if="sub">
        <p v-if="readOnly" class="subs-note" data-test="read-only" role="status">
          <Icon name="shield" :size="15" />订阅仍由 MediaHelp 管理，这里只能查看。
        </p>
        <p v-if="archived" class="subs-note" data-test="archived" role="status">
          <Icon name="alert" :size="15" />这个订阅已归档，不再运行。在列表里新建同一部作品会恢复它。
          <button
            type="button"
            class="m-btn m-btn-sm m-btn-ghost"
            data-action="cleanup"
            :disabled="readOnly"
            @click="archiveOpen = true"
          >
            清理文件…
          </button>
        </p>

        <SubscriptionHero :sub="sub" :now="now" :binding-label="bindingLabel" @open-job="openJob">
          <template v-if="!archived" #actions>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-primary"
              data-action="run"
              :disabled="readOnly || busy !== null || cooldown('run') > 0"
              @click="act('run')"
            >
              <Icon name="play" :size="14" />{{
                cooldown('run') > 0 ? `${cooldown('run')} 秒后再试` : '立即运行'
              }}
            </button>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-glass"
              data-action="search"
              title="只搜不转存，也不解锁"
              :disabled="readOnly || busy !== null || cooldown('search') > 0"
              @click="act('search')"
            >
              <Icon name="search" :size="14" />{{
                cooldown('search') > 0 ? `${cooldown('search')} 秒后再试` : '搜索预览'
              }}
            </button>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-glass"
              data-action="refetch"
              title="新文件核验成功后才清理旧版本"
              :disabled="readOnly || busy !== null"
              @click="refetchOpen = true"
            >
              <Icon name="refresh" :size="14" />重找
            </button>
            <button
              v-if="sub.lifecycle === 'active'"
              type="button"
              class="m-btn m-btn-sm m-btn-glass"
              data-action="pause"
              :disabled="readOnly || busy !== null || cooldown('pause') > 0"
              @click="act('pause')"
            >
              <Icon name="pause" :size="14" />暂停
            </button>
            <button
              v-else
              type="button"
              class="m-btn m-btn-sm m-btn-glass"
              data-action="resume"
              title="恢复后按定时运行，不会马上跑"
              :disabled="readOnly || busy !== null || cooldown('resume') > 0"
              @click="act('resume')"
            >
              <Icon name="play" :size="14" />恢复
            </button>
            <button
              type="button"
              class="m-btn m-btn-sm m-btn-ghost subs-archive"
              data-action="archive"
              :disabled="readOnly || busy !== null"
              @click="archiveOpen = true"
            >
              <Icon name="folder" :size="14" />归档
            </button>
          </template>
        </SubscriptionHero>

        <UnknownOutcome
          v-if="pendingAction && pendingIntent"
          :description="pendingIntent.description"
          can-resend
          :busy="busy !== null"
          @resend="act(pendingAction)"
          @dismiss="store.dismissIntent(pendingAction, id)"
        />

        <nav ref="tabsRef" class="m-seg subs-tabs" role="tablist" aria-label="订阅详情">
          <button
            type="button"
            role="tab"
            data-tab="items"
            :class="{ 'is-active': tab === 'items' }"
            :aria-selected="tab === 'items'"
            @click="setTab('items')"
          >
            {{ sub.media_type === 'tv' ? '季集' : '保存情况' }}
          </button>
          <button
            type="button"
            role="tab"
            data-tab="runs"
            :class="{ 'is-active': tab === 'runs' }"
            :aria-selected="tab === 'runs'"
            @click="setTab('runs')"
          >
            运行记录
          </button>
          <button
            type="button"
            role="tab"
            data-tab="sources"
            :class="{ 'is-active': tab === 'sources' }"
            :aria-selected="tab === 'sources'"
            @click="setTab('sources')"
          >
            自选来源
          </button>
          <button
            type="button"
            role="tab"
            data-tab="search"
            :class="{ 'is-active': tab === 'search' }"
            :aria-selected="tab === 'search'"
            @click="setTab('search')"
          >
            搜索预览
          </button>
          <button
            v-if="!archived"
            type="button"
            role="tab"
            data-tab="edit"
            :class="{ 'is-active': tab === 'edit' }"
            :aria-selected="tab === 'edit'"
            @click="setTab('edit')"
          >
            编辑<span v-if="editDirty" class="subs-tab-dot" aria-label="有没保存的修改" />
          </button>
        </nav>

        <section v-if="tab === 'items'" class="subs-panel" role="tabpanel">
          <p v-if="itemsError" class="subs-panel-error" role="alert">
            季集记录没读到：{{ describeMediaError(itemsError).message }}
            <button type="button" class="m-btn m-btn-sm m-btn-ghost" @click="loadItems(id)">
              重试
            </button>
          </p>
          <LoadingCard v-else-if="!itemsLoaded" message="正在读季集记录…" />
          <EpisodeMatrix
            v-else-if="sub.media_type === 'tv'"
            :items="items"
            :selection="sub.selection"
            :seasons="catalogSeasons"
          />
          <div v-else class="subs-movie" data-test="movie-state">
            <template v-if="movieCell">
              <b>{{ movieCell.label }}</b>
              <span v-if="movieCell.item.verified_at"
                >核验于 {{ formatDateTime(movieCell.item.verified_at) }}</span
              >
              <span v-if="movieCell.item.file_id"
                >网盘文件 <code>{{ movieCell.item.file_id }}</code></span
              >
              <span v-if="movieCell.item.artifact_id"
                >STRM <code>{{ movieCell.item.artifact_id }}</code></span
              >
            </template>
            <span v-else>还没有记录：订阅跑过一轮以后才有。</span>
          </div>
        </section>
        <section v-else-if="tab === 'runs'" class="subs-panel" role="tabpanel">
          <RunHistory :subscription-id="id" :reload-key="reloadKey" :now="now" @open="openJob" />
        </section>
        <section v-else-if="tab === 'sources'" class="subs-panel" role="tabpanel">
          <ManualSources
            :sub="sub"
            :reload-key="reloadKey"
            :read-only="readOnly"
            :now="now"
            @open-job="openJob"
          />
        </section>
        <section v-else-if="tab === 'search'" class="subs-panel" role="tabpanel">
          <SearchPreview
            :sub="sub"
            :job-id="searchJob"
            :reload-key="reloadKey"
            :read-only="readOnly"
            :starting="busy === 'search'"
            :now="now"
            @start="act('search')"
            @open-job="openJob"
          />
        </section>
        <section
          v-if="editOpened && !archived"
          v-show="tab === 'edit'"
          class="subs-panel"
          role="tabpanel"
        >
          <EditSubscription
            :key="id"
            :sub="sub"
            :read-only="readOnly"
            @dirty="editDirty = $event"
          />
        </section>
      </template>
    </div>
    <ArchiveDialog
      v-if="sub"
      :open="archiveOpen"
      :sub="sub"
      :account-label="accountLabel"
      @close="archiveOpen = false"
      @archived="onArchived"
      @cleaned="onCleaned"
      @open-job="openJobFromArchive"
    />
    <RefetchDialog
      v-if="sub && !archived"
      :open="refetchOpen"
      :sub="sub"
      :seasons="refetchSeasons"
      @close="refetchOpen = false"
      @done="onRefetched"
      @open-job="openJobFromRefetch"
    />
    <JobDrawer :job-id="selectedJob" :now="now" @close="closeJob" />
  </main>
</template>
