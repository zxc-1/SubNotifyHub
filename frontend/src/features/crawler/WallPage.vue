<script setup lang="ts">
// features/crawler/WallPage.vue —— 海报墙
// 结构：区头（tab + 刷新/导入/设置）→ 命中数大字 + 当前筛选（头顶铺一层当前页封面的色晕）
//       → 工具坞（搜索、时间/Emby 分段、疏密、板块 rail；滚动后收成一行玻璃胶囊吸顶）
//       → 按天分组的网格（骨架）→ 分页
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
import { useWallDensity } from './useWallDensity'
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

// 命中数下面那行：说清现在看的是什么，有筛选时给一键清除
const filterSummary = computed(() => {
  const f = wall.value.filters
  const parts = [f.section || '全部板块']
  parts.push(TIME_OPTIONS.find((o) => o.value === f.time)?.label ?? '全部')
  if (f.emby !== 'all') parts.push(f.emby === 'in' ? '已入库' : '未入库')
  if (f.query.trim()) parts.push(`搜索「${f.query.trim()}」`)
  return parts.join(' · ').replace(/ · 全部( · |$)/, '$1')
})
const hasFilters = computed(() => {
  const f = wall.value.filters
  return Boolean(f.section || f.query.trim() || f.time !== 'all' || f.emby !== 'all')
})
function clearFilters(): void {
  store.hydrateWall({ query: '', section: '', time: 'all', emby: 'all', page: 1 })
  void store.loadPosters()
}

// 头顶色晕：取当前页前三张的本地封面（浏览器已缓存）虚化成背景，换筛选颜色跟着变
const auraCovers = computed(() =>
  wall.value.posters
    .map((p) => String(p.cover ?? ''))
    .filter((c) => c.startsWith('/'))
    .slice(0, 3),
)

const { density, setDensity } = useWallDensity()

// 工具坞吸顶：哨兵滚出顶栏下方后，内层收成一行玻璃胶囊。
// 外层在文档里保持吸顶前的高度（min-height 撑住，多出来的部分透明、不拦点击），
// 布局高度一像素都不变：浏览器不做滚动锚定，也不会因为文档变矮把滚到底的 scrollY 往回夹
const dockSentinel = ref<HTMLElement | null>(null)
const dockEl = ref<HTMLElement | null>(null)
const dockStuck = ref(false)
const dockHoldHeight = ref(0)
let dockSentinelObserver: IntersectionObserver | null = null
function onDockSentinel([entry]: IntersectionObserverEntry[]): void {
  const el = dockEl.value
  if (!el || !entry) return
  // 手机上工具区不吸顶（position 不是 sticky），哨兵滚出去也不进入吸顶态
  const stuck = getComputedStyle(el).position === 'sticky' && !entry.isIntersecting
  if (stuck === dockStuck.value) return
  dockHoldHeight.value = stuck ? el.offsetHeight : 0
  dockStuck.value = stuck
}

// 按 / 聚焦搜索框（正在输入或开着弹层时不抢）
const searchEl = ref<HTMLInputElement | null>(null)
function onGlobalKeydown(e: KeyboardEvent): void {
  if (e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey) return
  const target = e.target as HTMLElement | null
  if (target?.closest?.('input, textarea, select, [contenteditable="true"]')) return
  if (wall.value.detailOpen || settingsOpen.value || importOpen.value) return
  e.preventDefault()
  searchEl.value?.focus()
}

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
  window.addEventListener('keydown', onGlobalKeydown)
  if (typeof IntersectionObserver !== 'undefined' && dockSentinel.value) {
    dockSentinelObserver = new IntersectionObserver(onDockSentinel, { rootMargin: '-84px 0px 0px 0px' })
    dockSentinelObserver.observe(dockSentinel.value)
  }
  store.bindRefresh()
  // 海报、板块、库存（板块排序用）与设置并行加载：搜索 provider 不依赖用户先打开设置弹窗。
  void store.loadPosters()
  void store.loadSections()
  void store.loadSectionStock()
  void store.loadSettings()
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKeydown)
  dockSentinelObserver?.disconnect()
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

        <section class="wall-hero">
          <div v-if="auraCovers.length" class="wall-aura" aria-hidden="true">
            <span v-for="c in auraCovers" :key="c" :style="{ backgroundImage: `url('${c.replace(/'/g, '%27')}')` }"></span>
          </div>
          <p class="wall-stat">
            <b id="wallCount" class="wall-stat-num">{{ totalText }}</b>
            <span class="wall-stat-unit">条</span>
          </p>
          <p class="wall-context">
            <span data-test="wall-summary">{{ filterSummary }}</span>
            <button v-if="hasFilters" type="button" class="wall-clear" data-test="wall-clear" @click="clearFilters">
              <Icon name="x" :size="12" />清除筛选
            </button>
          </p>
        </section>

        <div ref="dockSentinel" class="wall-dock-sentinel" aria-hidden="true"></div>
        <div
          ref="dockEl"
          class="wall-dock"
          :class="{ 'is-stuck': dockStuck }"
          :style="dockHoldHeight ? { minHeight: `${dockHoldHeight}px` } : undefined"
          data-test="wall-dock"
        >
          <div class="wall-dock-bar">
            <div class="wall-toolbar">
              <label class="wall-search">
                <Icon name="search" />
                <input
                  ref="searchEl"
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
                <kbd class="wall-search-key" aria-hidden="true">/</kbd>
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
              <div class="wall-density" role="group" aria-label="海报疏密">
                <button
                  type="button"
                  :class="{ on: density === 'comfy' }"
                  :aria-pressed="density === 'comfy' ? 'true' : 'false'"
                  data-test="density-comfy"
                  title="舒展"
                  aria-label="舒展"
                  @click="setDensity('comfy')"
                >
                  <svg width="15" height="15" viewBox="0 0 15 15" fill="currentColor" aria-hidden="true">
                    <rect x="1" y="1" width="5.5" height="13" rx="1.4" />
                    <rect x="8.5" y="1" width="5.5" height="13" rx="1.4" />
                  </svg>
                </button>
                <button
                  type="button"
                  :class="{ on: density === 'compact' }"
                  :aria-pressed="density === 'compact' ? 'true' : 'false'"
                  data-test="density-compact"
                  title="紧凑"
                  aria-label="紧凑"
                  @click="setDensity('compact')"
                >
                  <svg width="15" height="15" viewBox="0 0 15 15" fill="currentColor" aria-hidden="true">
                    <rect x="1" y="1" width="3.4" height="6" rx="0.9" />
                    <rect x="5.8" y="1" width="3.4" height="6" rx="0.9" />
                    <rect x="10.6" y="1" width="3.4" height="6" rx="0.9" />
                    <rect x="1" y="8" width="3.4" height="6" rx="0.9" />
                    <rect x="5.8" y="8" width="3.4" height="6" rx="0.9" />
                    <rect x="10.6" y="8" width="3.4" height="6" rx="0.9" />
                  </svg>
                </button>
              </div>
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
          </div>
        </div>

        <PosterGrid
          v-if="showSkeleton || filteredPosters.length > 0"
          class="wall-grid"
          :skeleton="showSkeleton"
          :density="density"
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
/* —— 命中数大字 + 头顶色晕 —— */
.wall-hero {
  position: relative;
  margin-top: 22px;
}
.wall-aura {
  position: absolute;
  top: -190px;
  left: -32px;
  right: -32px;
  height: 400px;
  z-index: -1;
  display: flex;
  overflow: hidden;
  pointer-events: none;
  opacity: 0.3;
  filter: blur(72px) saturate(1.4);
  -webkit-mask-image: linear-gradient(180deg, transparent, #000 30%, #000 45%, transparent 88%);
  mask-image: linear-gradient(180deg, transparent, #000 30%, #000 45%, transparent 88%);
}
.wall-aura span {
  flex: 1;
  background-position: center;
  background-size: cover;
}
:root[data-theme='light'] .wall-aura {
  opacity: 0.2;
}
.wall-stat {
  display: flex;
  align-items: baseline;
  gap: 8px;
}
.wall-stat-num {
  font-size: 44px;
  line-height: 1.05;
  font-weight: 750;
  letter-spacing: -0.03em;
  font-variant-numeric: tabular-nums;
  background: linear-gradient(120deg, var(--text-strong) 30%, color-mix(in srgb, var(--accent) 80%, var(--text-strong)));
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.wall-stat-unit {
  font-size: var(--fs-md);
  color: var(--muted);
}
.wall-context {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin-top: 6px;
  min-height: 22px;
  font-size: var(--fs-base);
  color: var(--muted);
}
.wall-clear {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: var(--fs-sm);
  color: var(--text-faint);
  transition: color var(--motion-fast) var(--easing);
}
.wall-clear:hover {
  color: var(--text);
}

/* —— 工具坞：平时两行铺开，滚过后收成一行玻璃胶囊吸在顶栏下 —— */
.wall-dock-sentinel {
  height: 1px;
  margin-top: 17px;
}
/* 外层只负责吸顶和撑住原高度；吸顶后多出来的下半截透明，点击穿透到下面的海报 */
.wall-dock {
  position: sticky;
  top: 84px;
  z-index: 20;
}
.wall-dock.is-stuck {
  pointer-events: none;
}
/* 内层排版；吸顶时的玻璃胶囊画在 ::before 上、向外溢出 8px / 10px，盒子本身不加内边距 */
.wall-dock-bar {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 14px;
  pointer-events: auto;
}
.wall-dock-bar::before {
  content: '';
  position: absolute;
  inset: -8px -10px;
  z-index: -1;
  border-radius: 20px;
  background: var(--glass-bg);
  -webkit-backdrop-filter: blur(22px) saturate(1.5);
  backdrop-filter: blur(22px) saturate(1.5);
  box-shadow:
    inset 0 0 0 1px var(--border),
    0 18px 44px -22px rgba(0, 0, 0, 0.75);
  opacity: 0;
  transition: opacity var(--motion) var(--easing);
  pointer-events: none;
}
.is-stuck .wall-dock-bar::before {
  opacity: 1;
}
.is-stuck .wall-dock-bar {
  flex-direction: row;
  align-items: center;
  gap: 12px;
}
.wall-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.is-stuck .wall-toolbar {
  flex-wrap: nowrap;
  order: 2;
  flex: none;
  gap: 8px;
}
.wall-search {
  flex: 1 1 320px;
  max-width: 520px;
  height: 42px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 8px 0 16px;
  border-radius: var(--radius-pill);
  color: var(--text-faint);
  background: var(--surface-1);
  box-shadow: inset 0 0 0 1px var(--border);
  transition:
    box-shadow var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.wall-search:focus-within {
  background: var(--surface-2);
  box-shadow:
    inset 0 0 0 1px color-mix(in srgb, var(--accent) 60%, var(--border)),
    0 0 0 4px color-mix(in srgb, var(--accent) 14%, transparent);
}
.is-stuck .wall-search {
  flex: 0 0 220px;
  height: 34px;
  padding-left: 12px;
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
.wall-search-key {
  flex: none;
  width: 22px;
  height: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 7px;
  font: inherit;
  font-size: var(--fs-xs);
  color: var(--text-faint);
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--border);
}
.wall-search:focus-within .wall-search-key {
  display: none;
}
.wall-toolbar-gap {
  flex: 1 1 0;
}
.is-stuck .wall-toolbar-gap {
  display: none;
}
.is-stuck .wall-toolbar :deep(.seg-prefix) {
  display: none;
}
.is-stuck .wall-toolbar :deep(.seg button) {
  height: 28px;
}
.is-stuck .wall-chip {
  height: 30px;
}
.wall-density {
  display: inline-flex;
  flex: none;
  gap: 2px;
  padding: 3px;
  border-radius: var(--radius-pill);
  background: var(--surface-1);
  box-shadow: inset 0 0 0 1px var(--border);
}
.wall-density button {
  width: 34px;
  height: 34px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  color: var(--text-faint);
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing);
}
.wall-density button:hover {
  color: var(--text);
}
.wall-density button.on {
  color: var(--text);
  background: var(--surface-3);
}
.is-stuck .wall-density button {
  width: 28px;
  height: 28px;
}
/* 板块：横向 chip rail（按库存量排序），选中态反白；还能滚的那一侧渐隐 */
.wall-rail {
  display: flex;
  gap: 8px;
  padding: 2px 0;
  overflow-x: auto;
  scrollbar-width: none;
  --rail-fade-start: 0px;
  --rail-fade-end: 0px;
  -webkit-mask-image: linear-gradient(90deg, transparent, #000 var(--rail-fade-start), #000 calc(100% - var(--rail-fade-end)), transparent);
  mask-image: linear-gradient(90deg, transparent, #000 var(--rail-fade-start), #000 calc(100% - var(--rail-fade-end)), transparent);
}
.is-stuck .wall-rail {
  order: 1;
  flex: 1 1 0;
  min-width: 0;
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
  box-shadow: inset 0 0 0 1px var(--border);
  transition:
    color var(--motion-fast) var(--easing),
    background var(--motion-fast) var(--easing),
    box-shadow var(--motion-fast) var(--easing);
}
.wall-chip:hover {
  color: var(--text);
  background: var(--surface-2);
}
.wall-chip.on {
  color: var(--bg);
  font-weight: 650;
  background: var(--text);
  box-shadow: 0 6px 18px -8px color-mix(in srgb, var(--text) 70%, transparent);
}
.wall-grid {
  margin-top: 26px;
}
.wall-empty {
  margin-top: 48px;
}
.wall-pager {
  margin-top: 52px;
}
/* 中屏：搜索独占一行，分段在下一行靠右；吸顶时放不下板块 rail，只留搜索和筛选 */
@media (max-width: 1240px) {
  .is-stuck .wall-rail {
    display: none;
  }
  .is-stuck .wall-dock-bar {
    justify-content: flex-end;
  }
  .is-stuck .wall-search {
    flex: 1 1 200px;
  }
  .is-stuck .wall-toolbar {
    flex: 1;
  }
}
@media (max-width: 1100px) {
  .wall-search {
    flex-basis: 100%;
    max-width: none;
  }
  .is-stuck .wall-search {
    flex: 1 1 160px;
  }
}
@media (max-width: 767px) {
  .wall-hero {
    margin-top: 14px;
  }
  .wall-stat-num {
    font-size: 34px;
  }
  .wall-aura {
    display: none;
  }
  /* 手机上屏幕有限：不吸顶 */
  .wall-dock {
    position: static;
  }
  .wall-dock-bar {
    gap: 10px;
  }
  .wall-dock-sentinel {
    margin-top: 12px;
  }
  .wall-toolbar {
    gap: 8px;
  }
  .wall-toolbar-gap,
  .wall-search-key {
    display: none;
  }
  /* 疏密切换只有两个图标，和搜索并排，不单独占一行 */
  .wall-search {
    flex: 1 1 160px;
    min-width: 0;
  }
  .wall-density {
    order: 1;
  }
  .wall-toolbar :deep(.wall-seg) {
    order: 2;
    flex: 1 1 auto;
  }
  .wall-grid {
    margin-top: 18px;
  }
}
@media (prefers-reduced-transparency: reduce) {
  .wall-dock-bar::before {
    -webkit-backdrop-filter: none;
    backdrop-filter: none;
    background: var(--glass-bg-strong);
  }
}
</style>
