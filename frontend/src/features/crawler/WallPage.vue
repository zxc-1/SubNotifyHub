<script setup lang="ts">
// features/crawler/WallPage.vue —— 海报墙
// 结构：区头（tab + 命中数 + 刷新/导入/设置）→ 搜索 + 时间/Emby 分段 → 板块 rail → 网格（骨架）→ 分页
// 筛选、分页、投递、导入守卫都走 store 与原有逻辑，本页只负责布局和接线。

import '@/styles/shared-base.css'
import './crawler.css'

import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { useToast } from '@/composables/useToast'
import { useDebouncedSync } from '@/composables/useDebouncedSync'

import Icon from '@/components/Icon.vue'
import EmptyState from '@/components/EmptyState.vue'
import CrawlerNav from './components/CrawlerNav.vue'
import CrawlerPager from './components/CrawlerPager.vue'
import CrawlerSeg from './components/CrawlerSeg.vue'
import CrawlerSettingsModal from './components/CrawlerSettingsModal.vue'
import CrawlerImportModal from './components/CrawlerImportModal.vue'
import PosterDetailModal from './components/PosterDetailModal.vue'
import PosterGrid from './components/PosterGrid.vue'
import { useCrawlerStore } from './store'
import { useCrawlerApi } from './api'
import { deliverTargetName } from './utils'
import { parseWallRoute, serializeWallRoute } from './wallQuery'
import type { Poster } from './api'

const store = useCrawlerStore()
const api = useCrawlerApi()
const toast = useToast()
const { wall, filteredPosters, totalPages, wallSections } = storeToRefs(store)
const route = useRoute()
const router = useRouter()

// 筛选和页码放进 URL：刷新、分享、从别的页面后退都回到同一屏。URL 没带筛选时保留 store 里的（在站内来回切不丢）。
const wallPath = route.path
const wallRouteState = computed(() => ({
  query: wall.value.filters.query,
  section: wall.value.filters.section,
  time: wall.value.filters.time,
  emby: wall.value.filters.emby,
  page: wall.value.page,
}))
const queryKey = (q: Record<string, string>): string => JSON.stringify(Object.entries(q).sort())
const routeQuery = (): Record<string, string> => serializeWallRoute(parseWallRoute(route.query))
if (Object.keys(routeQuery()).length) store.hydrateWall(parseWallRoute(route.query))

function syncUrl(): void {
  const next = serializeWallRoute(wallRouteState.value)
  if (queryKey(next) !== queryKey(route.query as Record<string, string>))
    void router.replace({ query: next })
}
watch(wallRouteState, syncUrl)
watch(
  () => route.query,
  () => {
    // 正在离开海报墙时 query 也会变，那不是在改筛选
    if (route.path !== wallPath) return
    if (queryKey(routeQuery()) === queryKey(serializeWallRoute(wallRouteState.value))) return
    store.hydrateWall(parseWallRoute(route.query))
    void store.loadPosters()
  },
)

const TIME_OPTIONS = [
  { value: '24h', label: '24 小时' },
  { value: '7d', label: '7 天' },
  { value: 'all', label: '全部' },
] as const
const EMBY_OPTIONS = [
  { value: 'all', label: '全部' },
  { value: 'in', label: '已入库' },
  { value: 'out', label: '未入库' },
] as const

function pickTime(v: string): void {
  store.setWallFilter('time', v as 'all' | '24h' | '7d')
}
function pickEmby(v: string): void {
  store.setWallFilter('emby', v as 'all' | 'in' | 'out')
}
function pickSection(v: string): void {
  store.setWallFilter('section', v)
}

// 板块 rail 两端的渐隐只在那一侧还有内容时出现，滚到头就收掉
const railEl = ref<HTMLElement | null>(null)
const railFade = ref({ start: false, end: false })
function updateRailFade(): void {
  const el = railEl.value
  if (!el) return
  const max = el.scrollWidth - el.clientWidth
  railFade.value = { start: el.scrollLeft > 1, end: max - el.scrollLeft > 1 }
}
let railObserver: ResizeObserver | null = null
watch(railEl, (el) => {
  railObserver?.disconnect()
  if (el && typeof ResizeObserver !== 'undefined') {
    railObserver = new ResizeObserver(updateRailFade)
    railObserver.observe(el)
  }
  updateRailFade()
})
watch(wallSections, () => void nextTick(updateRailFade))

// 板块 rail：鼠标滚轮纵向滚动转成横向（触控板的横向手势原样放行）；到头后不吞事件，页面照常滚动。
function onRailWheel(e: WheelEvent): void {
  if (Math.abs(e.deltaX) >= Math.abs(e.deltaY)) return
  const el = e.currentTarget as HTMLElement
  const max = el.scrollWidth - el.clientWidth
  if (max <= 0) return
  const next = Math.max(0, Math.min(max, el.scrollLeft + e.deltaY))
  if (next === el.scrollLeft) return
  e.preventDefault()
  el.scrollLeft = next
}

const { model: queryModel, flush: flushQuery } = useDebouncedSync(
  () => wall.value.filters.query,
  (v) => store.setWallFilter('query', v),
  300,
)

// 服务端分页后 wall.posters 只含当前页，命中数用服务端返回的全库数 wall.total。
const totalText = computed(() => wall.value.total.toLocaleString())

// 详情主按钮写明投到哪：取设置里的默认目标与 115 目录（设置未加载时留空，按钮退回「投递」）。
type DeliverDefaults = { target?: string; directory_label_115?: string }
const deliverDefaults = computed(() => (store.settings?.defaults ?? {}) as DeliverDefaults)
const deliverTarget = computed(() => deliverTargetName(deliverDefaults.value.target))
const deliverNote = computed(() => {
  if (deliverTarget.value === 'CloudDrive2') return '保存位置在「配置 → CloudDrive2」中管理'
  if (deliverTarget.value === '115') {
    const label = String(deliverDefaults.value.directory_label_115 ?? '').trim()
    return label ? `保存至 115 · ${label}` : '保存至 115 默认离线目录'
  }
  return ''
})

// 刷新保留现有海报（只转刷新图标），首屏 / 翻页 / 换筛选显示骨架。
const refreshing = ref(false)
const showSkeleton = computed(() => wall.value.loading && !refreshing.value)

function goto(p: number): void {
  store.setWallPage(p)
  if (typeof window !== 'undefined') {
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
}

async function onRefresh(): Promise<void> {
  refreshing.value = true
  try {
    await store.loadPosters(true)
  } finally {
    refreshing.value = false
  }
  if (!wall.value.error) toast.success('已刷新海报墙')
}

const settingsOpen = ref(false)
function openSettings(): void {
  settingsOpen.value = true
}
function closeSettings(): void {
  settingsOpen.value = false
}

// ----- 数据导入向导 -----
const importOpen = ref(false)
const isImportBusy = ref(false)
function openImport(): void {
  importOpen.value = true
}
function closeImport(): void {
  importOpen.value = false
}
function onImportBusyChange(busy: boolean): void {
  isImportBusy.value = busy
}
async function onImported(): Promise<void> {
  // 清理 posters GET 缓存，避免后续普通 loadPosters 命中旧列表；再强制刷新。
  // 完成 toast 由 store 全局发出（切页后也可见），此处只负责刷墙，避免 WallPage 上重复弹提示。
  api.posters.clearCache()
  await store.loadPosters(true)
}

// submitting/polling 期间阻止 SPA 导航，避免 route-change abort apply 或让后台 job 变 orphan。
// 但强制认证跳转（/login 或已登出）必须放行，避免与 401 登录跳转互锁。
onBeforeRouteLeave((to) => {
  if (!isImportBusy.value) return true
  const path = (to as { path?: string })?.path ?? ''
  const isPublicRoute = (to as { meta?: { public?: boolean } })?.meta?.public === true
  if (path === '/login' || isPublicRoute) {
    isImportBusy.value = false
    return true
  }
  toast.info('导入进行中，完成后再离开')
  return false
})

async function onDeliver(id: Poster['id'], selectedArticleId?: string): Promise<boolean> {
  const p = wall.value.posters.find((x) => String(x.id) === String(id))
  if (p) toast.info(`正在投递「${p.title.slice(0, 20)}…」`)
  const r = await store.deliverPoster(id, selectedArticleId)
  const status = String(r.status ?? '').toLowerCase()
  const accepted = Boolean(r.ok && (r.queued || (r.already && status !== 'failed')))
  if (!r.ok || !accepted) {
    toast.error(`投递失败：${r.detail ?? '任务未入队'}`)
  } else if (r.requeued) {
    toast.success(`已重新加入 ${r.deliverTo || '默认'} 投递队列`)
  } else if (r.already && status === 'success') {
    toast.success(`已完成 ${r.deliverTo || '默认'} 投递，无需重复提交`)
  } else if (r.already) {
    toast.info(`已在 ${r.deliverTo || '默认'} 投递队列中`)
  } else {
    toast.success(`已加入 ${r.deliverTo || '默认'} 投递队列`)
  }
  return accepted
}

async function onOpen(id: Poster['id']): Promise<void> {
  await store.openPosterDetail(id)
}

function onClose(): void {
  store.closePosterDetail()
}

async function onDeliverFromModal(
  requestedId: Poster['id'],
  selectedArticleId: string,
): Promise<void> {
  const accepted = await onDeliver(requestedId, selectedArticleId)
  if (accepted) store.closePosterDetail()
}

async function onRefreshExternalMeta(id: Poster['id']): Promise<void> {
  const r = await store.refreshPosterExternalMeta(id)
  if (!r.ok) toast.error(`补全第三方资料失败：${r.detail ?? '未知错误'}`)
}

onMounted(() => {
  syncUrl()
  store.bindRefresh()
  // 海报、板块、库存（板块排序用）与设置并行加载：搜索 provider 不依赖用户先打开设置弹窗。
  void store.loadPosters()
  void store.loadSections()
  void store.loadSectionStock()
  void store.loadSettings()
})
onBeforeUnmount(() => {
  railObserver?.disconnect()
  store.dispose()
})
</script>

<template>
  <div class="legacy-page-crawler">
    <main class="page" id="page-wall">
      <div class="page-inner">
        <CrawlerNav active="wall" title="海报墙">
          <template #actions>
            <span class="nav-count">共 <b id="wallCount">{{ totalText }}</b> 条</span>
            <button
              id="btnRefresh"
              type="button"
              class="nav-icon"
              :class="{ 'is-busy': refreshing }"
              title="刷新"
              aria-label="刷新"
              @click="onRefresh"
            >
              <Icon name="refresh" />
            </button>
            <button
              type="button"
              class="nav-icon"
              data-test="crawler-import-open"
              title="导入数据"
              aria-label="导入 NSFW 数据"
              @click="openImport"
            >
              <Icon name="import" />
            </button>
            <button type="button" class="nav-icon" title="设置" aria-label="设置" @click="openSettings">
              <Icon name="settings" />
            </button>
          </template>
        </CrawlerNav>

        <div class="wall-toolbar">
          <label class="wall-search">
            <Icon name="search" />
            <input
              v-model="queryModel"
              id="searchInput"
              type="text"
              aria-label="搜索海报（番号 / 标题 / TID）"
              placeholder="搜索番号、标题或 TID"
              autocomplete="off"
              spellcheck="false"
              @change="flushQuery"
              @keydown.enter.prevent="flushQuery"
            />
          </label>
          <span class="wall-toolbar-gap" aria-hidden="true"></span>
          <CrawlerSeg
            class="wall-seg"
            data-test="wall-time"
            label="时间范围"
            :options="TIME_OPTIONS"
            :model-value="String(wall.filters.time)"
            @update:model-value="pickTime"
          />
          <CrawlerSeg
            class="wall-seg"
            data-test="wall-emby"
            label="Emby 入库状态"
            prefix="Emby"
            :options="EMBY_OPTIONS"
            :model-value="String(wall.filters.emby)"
            @update:model-value="pickEmby"
          />
        </div>

        <div
          v-if="wallSections.length"
          ref="railEl"
          class="wall-rail"
          :class="{ 'fade-start': railFade.start, 'fade-end': railFade.end }"
          role="group"
          aria-label="板块"
          data-test="section-rail"
          @wheel="onRailWheel"
          @scroll.passive="updateRailFade"
        >
          <button
            type="button"
            class="wall-chip"
            :class="{ on: wall.filters.section === '' }"
            :aria-pressed="wall.filters.section === '' ? 'true' : 'false'"
            data-value=""
            @click="pickSection('')"
          >
            全部
          </button>
          <button
            v-for="s in wallSections"
            :key="s"
            type="button"
            class="wall-chip"
            :class="{ on: wall.filters.section === s }"
            :aria-pressed="wall.filters.section === s ? 'true' : 'false'"
            :data-value="s"
            @click="pickSection(s)"
          >
            {{ s }}
          </button>
        </div>

        <PosterGrid
          v-if="showSkeleton || filteredPosters.length > 0"
          class="wall-grid"
          :skeleton="showSkeleton"
          @open="onOpen"
          @deliver="onDeliver"
        />

        <EmptyState
          v-else-if="!wall.loading"
          id="wallEmpty"
          class="wall-empty"
          icon="film"
          :title="wall.error ? '加载失败' : '暂无内容'"
          :description="wall.error || '试试切换时间范围、板块，或新建一条抓取任务'"
        >
          <router-link
            v-if="!wall.error"
            id="btnEmptyNewTask"
            :to="{ path: '/admin/crawler/tasks', query: { new: '1' } }"
            class="btn btn-primary"
          >
            <Icon name="plus" />
            新建抓取任务
          </router-link>
        </EmptyState>

        <CrawlerPager
          v-if="wall.total > 0 && totalPages > 1"
          id="pager"
          class="wall-pager"
          :page="wall.page"
          :total-pages="totalPages"
          @go="goto"
        />
      </div>
    </main>

    <CrawlerSettingsModal :open="settingsOpen" @close="closeSettings" />

    <CrawlerImportModal
      :open="importOpen"
      @close="closeImport"
      @imported="onImported"
      @busy-change="onImportBusyChange"
    />

    <PosterDetailModal
      :open="wall.detailOpen"
      :loading="wall.detailLoading"
      :detail="wall.detail"
      :search-providers="store.searchProviders"
      :deliver-target="deliverTarget"
      :deliver-note="deliverNote"
      :can-prev="store.canStepDetail(-1)"
      :can-next="store.canStepDetail(1)"
      @step="store.stepPosterDetail($event)"
      @close="onClose"
      @deliver="onDeliverFromModal"
      @refresh="onRefreshExternalMeta"
    />
  </div>
</template>

<style scoped>
/* 搜索定宽；时间 / Emby 两组常用筛选外露为分段，免二次点击 */
.wall-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 18px;
}
.wall-search {
  flex: 1 1 320px;
  max-width: 520px;
  height: 40px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 16px;
  border-radius: var(--radius-pill);
  color: var(--text-faint);
  background: var(--surface-1);
  border: 1px solid var(--border);
  transition:
    border-color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.wall-search:focus-within {
  border-color: color-mix(in srgb, var(--accent) 55%, var(--border));
  background: var(--surface-2);
}
.wall-search input {
  flex: 1;
  min-width: 0;
  height: 100%;
  background: transparent;
  border: 0;
  outline: 0;
  color: var(--text);
  font-size: var(--fs-md);
}
.wall-search input::placeholder {
  color: var(--text-faint);
}
.wall-toolbar-gap {
  flex: 1 1 0;
}
/* 板块：横向 chip rail（按库存量排序），选中态反白；还能滚的那一侧渐隐 */
.wall-rail {
  display: flex;
  gap: 8px;
  margin-top: 14px;
  padding: 2px 0;
  overflow-x: auto;
  scrollbar-width: none;
  --rail-fade-start: 0px;
  --rail-fade-end: 0px;
  -webkit-mask-image: linear-gradient(
    90deg,
    transparent,
    #000 var(--rail-fade-start),
    #000 calc(100% - var(--rail-fade-end)),
    transparent
  );
  mask-image: linear-gradient(
    90deg,
    transparent,
    #000 var(--rail-fade-start),
    #000 calc(100% - var(--rail-fade-end)),
    transparent
  );
}
.wall-rail.fade-start {
  --rail-fade-start: 40px;
}
.wall-rail.fade-end {
  --rail-fade-end: 56px;
}
.wall-rail::-webkit-scrollbar {
  display: none;
}
.wall-chip {
  flex: none;
  height: 32px;
  padding: 0 14px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-base);
  white-space: nowrap;
  color: var(--muted);
  background: var(--surface-1);
  border: 1px solid var(--border);
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.wall-chip:hover {
  color: var(--text);
  background: var(--surface-2);
}
.wall-chip.on {
  color: var(--bg);
  font-weight: 600;
  background: var(--text);
  border-color: transparent;
}
.wall-grid {
  margin-top: 24px;
}
.wall-empty {
  margin-top: 48px;
}
.wall-pager {
  margin-top: 52px;
}
/* 中屏：搜索独占一行，两组分段在下一行靠右 */
@media (max-width: 1100px) {
  .wall-search {
    flex-basis: 100%;
    max-width: none;
  }
}
@media (max-width: 767px) {
  .wall-toolbar {
    margin-top: 12px;
    gap: 8px;
  }
  .wall-toolbar-gap {
    display: none;
  }
  .wall-toolbar :deep(.wall-seg) {
    flex: 1 1 auto;
  }
  .wall-grid {
    margin-top: 18px;
  }
}
</style>
