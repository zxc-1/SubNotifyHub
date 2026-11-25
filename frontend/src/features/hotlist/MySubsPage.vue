<script setup lang="ts">
// features/hotlist/MySubsPage.vue —— 热榜订阅 · 我的订阅
// 骨架：模块 tab（兼标题）+ 链接订阅 / 订阅榜单 → 全局开关提示 → 工具条（抓取状态 + 计数 / 搜索 / 类型 / 海报与紧凑）→ 货架 → 分页。
// 这个定制版没有热榜推送：轮询只给新上榜、符合规则的条目建 MediaHelp 订阅，状态只说抓取是否正常（方案 §7.3）；
// 暂停的订阅照常抓取但不自动建订阅，卡片上标「已暂停」并给「恢复」。
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useToast } from '@/composables/useToast'
import { useConfirm } from '@/composables/useConfirm'
import { useDebouncedSync } from '@/composables/useDebouncedSync'
import EmptyState from '@/components/EmptyState.vue'
import ErrorCard from '@/components/ErrorCard.vue'
import FilterChip from '@/components/FilterChip.vue'
import Icon from '@/components/Icon.vue'
import LoadingCard from '@/components/LoadingCard.vue'
import HotlistChrome from './components/HotlistChrome.vue'
import SubShelf from './components/SubShelf.vue'
import ItemsDrawer from './components/ItemsDrawer.vue'
import EditRulesDrawer from './components/EditRulesDrawer.vue'
import { useHotlistStore } from './store'
import type { AutoRules, Subscription, SubscriptionPrecondition } from './api'
import { getListTitle, slicePage } from './utils'
import {
  FETCH_STATE,
  LONG_TOAST_MS,
  backfillRange,
  backfillToast,
  chatLabel,
  fetchState,
  filterSubRows,
  listKind,
  pollIntervalText,
  resumeToast,
  subKindOptions,
  subStatusCounts,
  subscriptionPrecondition,
  type FetchState,
  type ListKind,
  type SubRow,
} from './hotlistView'

const store = useHotlistStore()
const toast = useToast()
const { confirm } = useConfirm()
const { subs, filters, drawer, editing, subsPage, subsPageSize } = storeToRefs(store)

const keyOf = (s: Subscription) => `${s.chat_id}::${s.list_key}`
const titleOf = (s: Subscription) => getListTitle(s.list_key, store.snapshotFor(s.list_key), store.builtins)
const chatText = (s: Subscription) => chatLabel(s.chat_id, store.prefChatId).text
// 榜单检查关闭时为空串：货架不再说「约每小时检查 / 自动重试」
const pollText = computed(() => (store.hotlistEnabled ? pollIntervalText(store.pollIntervalSec) : ''))

// ----- 筛选：抓取状态（带计数）/ 搜索 / 类型 -----
const rows = computed<SubRow[]>(() =>
  subs.value.map((sub) => ({ sub, title: titleOf(sub), state: fetchState(store.snapshotFor(sub.list_key)), kind: listKind(sub.list_key).kind })),
)
const filtered = computed(() => filterSubRows(rows.value, filters.value))
const counts = computed(() => subStatusCounts(rows.value, filters.value))

const STATUS_FILTERS: Array<{ value: '' | FetchState; label: string }> = [
  { value: '', label: '全部' },
  { value: 'ok', label: FETCH_STATE.ok.text },
  { value: 'error', label: FETCH_STATE.error.text },
  { value: 'pending', label: FETCH_STATE.pending.text },
]
const countOf = (v: '' | FetchState) => counts.value[v || 'all']
function setStatus(v: '' | FetchState): void {
  filters.value.status = v
  store.setSubsPage(1)
}

// 类型只列现有订阅里有的；只有一种时不显示。删掉某类最后一个订阅后，自动清掉指向它的筛选
const kindOptions = computed(() => subKindOptions(rows.value))
const kindChipOptions = computed(() => [{ value: '', label: '全部' }, ...kindOptions.value])
const kindModel = computed({
  get: () => filters.value.kind,
  set: (v: string) => {
    filters.value.kind = v as '' | ListKind
    store.setSubsPage(1)
  },
})
watch(kindOptions, (opts) => {
  if (filters.value.kind && !opts.some((o) => o.value === filters.value.kind)) kindModel.value = ''
})

const { model: searchModel, flush: flushSearch } = useDebouncedSync(
  () => filters.value.search,
  (v) => store.setFilterSearch(v),
  300,
)

// ----- 海报 / 紧凑视图（记在本地） -----
type ViewMode = 'poster' | 'compact'
const VIEW_KEY = 'snh_hotlist_view'
function readView(): ViewMode {
  try {
    return localStorage.getItem(VIEW_KEY) === 'compact' ? 'compact' : 'poster'
  } catch {
    return 'poster'
  }
}
const view = ref<ViewMode>(readView())
function setView(v: ViewMode): void {
  view.value = v
  try {
    localStorage.setItem(VIEW_KEY, v)
  } catch {
    // 隐私模式下写不进去，只影响下次打开时的默认视图
  }
}
const VIEWS: Array<{ value: ViewMode; label: string; title: string }> = [
  { value: 'poster', label: '海报', title: '每个订阅一排海报' },
  { value: 'compact', label: '紧凑', title: '只看名称、状态和规则' },
]

// ----- 分页：货架高度不一，不做虚拟列表；页码在 store，这里切片 -----
const toolbarRef = ref<HTMLElement | null>(null)
const totalPages = computed(() => Math.max(1, Math.ceil(filtered.value.length / Math.max(1, subsPageSize.value))))
const paged = computed(() => slicePage(filtered.value, subsPage.value, subsPageSize.value))
watch(totalPages, (tp) => {
  if (subsPage.value > tp) store.setSubsPage(tp)
})
function gotoPage(p: number): void {
  store.setSubsPage(Math.min(totalPages.value, Math.max(1, p)))
  // 分页条在列表底部，翻页后回到工具条，从新一页的第一条看起
  toolbarRef.value?.scrollIntoView?.({ block: 'start' })
}

// ----- 补抓：每点一次处理下一页，会建订阅并往会话发一条 Telegram 汇总，所以先确认；只锁正在补抓的那一条 -----
const backfilling = reactive(new Set<string>())
async function onBackfill(sub: Subscription): Promise<void> {
  const key = keyOf(sub)
  if (backfilling.has(key)) return
  const title = titleOf(sub)
  const { from, to } = backfillRange(sub)
  const ok = await confirm({
    title: `补抓第 ${from}–${to} 名？`,
    message: `处理「${title}」第 ${from}–${to} 名：给符合规则的条目建订阅，并往「${chatText(sub)}」发一条 Telegram 汇总。可能要等一两分钟。`,
    okText: '开始补抓',
  })
  if (!ok) return
  backfilling.add(key)
  try {
    const r = await store.backfillNext(Number(sub.chat_id), sub.list_key)
    if (r.ok) {
      const t = backfillToast(r.result)
      toast[t.tone](`${title} · ${t.text}`)
      await store.loadList()
    } else if (r.timeout) {
      // 只是没等到结果：这一页可能已经建了订阅、游标也可能已推进
      toast.warn(`${title}：没等到补抓结果，后端可能还在处理。稍后刷新看看，先别重复点。`)
      await store.loadList()
    } else {
      toast.error(`补抓失败：${r.detail ?? ''}`)
    }
  } finally {
    backfilling.delete(key)
  }
}

// ----- 暂停 / 恢复：写回 notify_new_items（后端 read_paused 读它）。暂停只停自动建订阅，榜单照常抓取 -----
const toggling = reactive(new Set<string>())
async function setPaused(sub: Subscription, paused: boolean): Promise<void> {
  const key = keyOf(sub)
  if (toggling.has(key)) return
  toggling.add(key)
  try {
    const r = await store.patchSubscription(Number(sub.chat_id), sub.list_key, { notify_new_items: !paused }, subscriptionPrecondition(sub))
    if (r?.ok === false) {
      toast.error(`${paused ? '暂停' : '恢复'}失败：${r.detail ?? ''}`)
      return
    }
    if (paused) {
      toast.success(`已暂停「${titleOf(sub)}」`)
    } else {
      const t = resumeToast(titleOf(sub), r.result)
      if (t.long) toast.success(t.text, { duration: LONG_TOAST_MS })
      else toast.success(t.text)
    }
    await store.loadList()
  } finally {
    toggling.delete(key)
  }
}
async function onPause(sub: Subscription): Promise<void> {
  const ok = await confirm({
    title: '暂停订阅',
    message: `暂停「${titleOf(sub)}」在「${chatText(sub)}」的订阅？暂停期间榜单照常抓取，但新上榜的条目不会自动建订阅；恢复后从当时的榜单接着追，暂停期间上榜的需要手动补抓。已经建好的 MediaHelp 订阅不受影响。`,
    okText: '暂停',
  })
  if (ok) await setPaused(sub, true)
}

async function onDelete(sub: Subscription): Promise<void> {
  const yes = await confirm({
    title: '删除订阅',
    message: `删除「${titleOf(sub)}」在「${chatText(sub)}」的订阅？它的忽略标记会一起清掉；已经建好的 MediaHelp 订阅不受影响。`,
    okText: '删除',
    danger: true,
  })
  if (!yes) return
  const r = await store.removeSubscription(Number(sub.chat_id), sub.list_key)
  if (r?.ok === false) {
    toast.error(`删除失败：${r.detail ?? ''}`)
    return
  }
  toast.success('已删除')
  await store.loadList()
}

// ----- 编辑规则抽屉 / 条目抽屉 -----
const editingSnapshot = ref<Subscription | null>(null)
const rulesError = ref('')
const rulesConflict = ref(false)
const rulesDeleted = ref(false)
const rulesReloadKey = ref(0)
function clearRulesError(): void {
  rulesError.value = ''
  rulesConflict.value = false
  rulesDeleted.value = false
}
function openEditing(sub: Subscription): void {
  editingSnapshot.value = JSON.parse(JSON.stringify(sub)) as Subscription
  clearRulesError()
  store.openEditing(sub.list_key, Number(sub.chat_id))
}
const editingSub = computed<Subscription | null>(() => {
  if (!editing.value.open || !editing.value.listKey) return null
  return subs.value.find((s) => s.list_key === editing.value.listKey && Number(s.chat_id) === editing.value.chatId) ?? editingSnapshot.value
})
const savingRules = ref(false)
async function onSaveRules(patch: { auto_rules: AutoRules; top_n: number | null }, expected?: SubscriptionPrecondition): Promise<void> {
  const sub = editingSub.value
  if (!sub || savingRules.value) return
  savingRules.value = true
  try {
    const r = await store.patchSubscription(Number(sub.chat_id), sub.list_key, patch, expected)
    if (r?.ok === false) {
      rulesError.value = r.detail ?? '保存失败，草稿已保留。请稍后重试。'
      rulesConflict.value = r.status === 409
      rulesDeleted.value = r.status === 404
      toast.error(`保存失败：${r.detail ?? ''}`)
      return
    }
    toast.success('规则已保存')
    store.closeEditing()
    await store.loadList()
  } finally {
    savingRules.value = false
  }
}

async function onReloadRules(): Promise<void> {
  if (savingRules.value) return
  const ok = await confirm({
    title: '重新加载规则？',
    message: '这会放弃当前未保存的草稿，重新加载服务器上的最新规则。确认后请核对规则，再重新编辑保存。',
    okText: '放弃草稿并重新加载',
  })
  if (!ok) return
  savingRules.value = true
  try {
    await store.loadList()
    if (store.error || store.degradedDetail) {
      rulesError.value = `重新加载失败：${store.error ?? store.degradedDetail}。草稿已保留。`
      return
    }
    const fresh = subs.value.find(s => s.list_key === editing.value.listKey && Number(s.chat_id) === editing.value.chatId)
    if (!fresh) {
      rulesError.value = '这个订阅已被删除，草稿已保留。请关闭抽屉并刷新列表。'
      rulesDeleted.value = true
      rulesConflict.value = false
      return
    }
    editingSnapshot.value = JSON.parse(JSON.stringify(fresh)) as Subscription
    clearRulesError()
    rulesReloadKey.value += 1
  } finally {
    savingRules.value = false
  }
}

const drawerSnapshot = computed(() => (drawer.value.listKey ? (store.snapshotFor(drawer.value.listKey) ?? null) : null))
const drawerTitle = computed(() => (drawer.value.listKey ? getListTitle(drawer.value.listKey, drawerSnapshot.value, store.builtins) : ''))

watch(
  () => store.degradedDetail,
  (v) => {
    if (v) toast.warn(v)
  },
)
onMounted(() => {
  void store.loadList()
})
onBeforeUnmount(() => {
  store.dispose()
})
</script>

<template>
  <HotlistChrome>
    <template #actions>
      <button type="button" class="m-btn m-btn-glass" @click="store.openAddModal()"><Icon name="link" :size="15" />链接订阅</button>
      <RouterLink to="/admin/hotlist/builtins" class="m-btn m-btn-primary"><Icon name="plus" :size="15" />订阅榜单</RouterLink>
    </template>

    <ErrorCard v-if="store.error" :message="store.error" :retry="() => store.loadList()" />
    <LoadingCard v-if="store.loading && !store.ready" message="加载订阅…" />
    <template v-else-if="store.ready">
      <EmptyState
        v-if="!subs.length"
        id="mysubsEmpty"
        icon="star"
        title="还没有订阅"
        description="从发现榜单挑一个订阅，或者用页头的「链接订阅」粘贴豆瓣片单链接。新上榜、符合规则的条目会自动建 MediaHelp 订阅。"
      >
        <RouterLink to="/admin/hotlist/builtins" class="m-btn m-btn-primary m-btn-sm">去发现榜单</RouterLink>
      </EmptyState>

      <template v-else>
        <p v-if="store.hotlistEnabled && store.autoCreateEnabled" class="hl-lede">
          {{ pollText }}检查一次榜单，新上榜、符合规则的条目自动建 MediaHelp 订阅；排在更后面的，用「补抓」一页一页处理。
        </p>

        <div ref="toolbarRef" class="m-toolbar hl-toolbar">
          <div class="hl-qf-group" role="group" aria-label="按抓取状态筛选">
            <button
              v-for="f in STATUS_FILTERS"
              :key="f.value || 'all'"
              type="button"
              class="m-qf"
              :class="{ 'is-active': filters.status === f.value, 'tone-err': f.value === 'error' && countOf('error') > 0 }"
              :aria-pressed="filters.status === f.value"
              @click="setStatus(f.value)"
            >
              {{ f.label }}<span class="m-qf-n m-num">{{ countOf(f.value) }}</span>
            </button>
          </div>
          <span class="m-spacer" />
          <label class="m-search hl-search">
            <Icon name="search" :size="15" />
            <input
              v-model="searchModel"
              type="search"
              placeholder="搜索榜单名或 Key"
              aria-label="搜索订阅"
              autocomplete="off"
              spellcheck="false"
              @change="flushSearch"
              @keydown.enter.prevent="flushSearch"
            />
          </label>
          <FilterChip v-if="kindOptions.length > 1" v-model="kindModel" label="类型" :options="kindChipOptions" />
          <div class="m-seg is-sm" role="group" aria-label="订阅视图">
            <button
              v-for="v in VIEWS"
              :key="v.value"
              type="button"
              :class="{ 'is-active': view === v.value }"
              :aria-pressed="view === v.value"
              :title="v.title"
              @click="setView(v.value)"
            >
              {{ v.label }}
            </button>
          </div>
        </div>

        <EmptyState v-if="!filtered.length" icon="search" title="没有匹配的订阅" description="换个筛选条件，或清空筛选看全部">
          <button type="button" class="m-btn m-btn-glass m-btn-sm" @click="store.resetFilters()">清空筛选</button>
        </EmptyState>
        <div v-else class="hl-shelves">
          <SubShelf
            v-for="r in paged"
            :key="keyOf(r.sub)"
            :sub="r.sub"
            :title="r.title"
            :snapshot="store.snapshotFor(r.sub.list_key) ?? null"
            :ignore-count="store.ignoreCountFor(Number(r.sub.chat_id), r.sub.list_key)"
            :pref-chat-id="store.prefChatId"
            :compact="view === 'compact'"
            :busy="backfilling.has(keyOf(r.sub))"
            :toggling="toggling.has(keyOf(r.sub))"
            :auto-create="store.autoCreateEnabled"
            :poll-text="pollText"
            @backfill="onBackfill(r.sub)"
            @edit="openEditing(r.sub)"
            @view="store.openDrawer(r.sub.list_key, Number(r.sub.chat_id))"
            @pause="onPause(r.sub)"
            @resume="setPaused(r.sub, false)"
            @delete="onDelete(r.sub)"
          />
        </div>

        <nav v-if="totalPages > 1" class="hl-pager" aria-label="订阅分页">
          <button type="button" class="m-btn m-btn-glass m-btn-sm" :disabled="subsPage <= 1" @click="gotoPage(subsPage - 1)">上一页</button>
          <span class="hl-pager-info m-num">{{ subsPage }} / {{ totalPages }} · 共 {{ filtered.length }} 个</span>
          <button type="button" class="m-btn m-btn-glass m-btn-sm" :disabled="subsPage >= totalPages" @click="gotoPage(subsPage + 1)">下一页</button>
        </nav>
      </template>
    </template>

    <ItemsDrawer :open="drawer.open" :title="drawerTitle" :list-key="drawer.listKey" :snapshot="drawerSnapshot" @close="store.closeDrawer()" />
    <EditRulesDrawer
      :open="editing.open && !!editingSub"
      :sub="editingSub"
      :title="editingSub ? titleOf(editingSub) : ''"
      :pref-chat-id="store.prefChatId"
      :saving="savingRules"
      :save-error="rulesError"
      :conflict="rulesConflict"
      :deleted="rulesDeleted"
      :reload-key="rulesReloadKey"
      @close="store.closeEditing()"
      @save="onSaveRules"
      @reload="onReloadRules"
    />
  </HotlistChrome>
</template>

<style scoped>
.hl-lede {
  margin: -4px 0 14px;
  max-width: 760px;
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
/* 翻页后回到工具条，留出吸顶顶栏的高度 */
.hl-toolbar {
  scroll-margin-top: 80px;
}
.hl-qf-group {
  display: flex;
  align-items: center;
  gap: 2px;
}
.m-qf {
  flex-shrink: 0;
  white-space: nowrap;
}
.m-search.hl-search {
  flex: 0 1 280px;
}
.hl-shelves {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.hl-pager {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  margin-top: 22px;
}
.hl-pager-info {
  font-size: var(--fs-sm);
  color: var(--m-text-3);
}
@media (max-width: 768px) {
  /* 状态按钮单独一行、可横向滑动；搜索 / 类型 / 视图放下一行，类型下拉不被滚动容器裁掉 */
  .hl-qf-group {
    flex: 1 1 100%;
    overflow-x: auto;
    scrollbar-width: none;
  }
  .hl-qf-group::-webkit-scrollbar {
    display: none;
  }
  .hl-toolbar .m-spacer {
    display: none;
  }
  .m-search.hl-search {
    flex: 1 1 160px;
  }
  .hl-shelves {
    gap: 10px;
  }
}
</style>
