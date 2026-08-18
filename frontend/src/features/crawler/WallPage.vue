<script setup lang="ts">
// features/crawler/WallPage.vue —— 旧版蓝本：templates/pages/admin_crawler.html #page-wall
// 结构：.legacy-page-crawler > .page#page-wall > .page-inner > [page-header + filter-bar-compact + poster-grid + empty-state + pager + posterModal]

import '@/styles/shared-base.css'
import './crawler.css'

import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { onBeforeRouteLeave } from 'vue-router'
import { useToast } from '@/composables/useToast'
import { useDebouncedSync } from '@/composables/useDebouncedSync'

import Icon from '@/components/Icon.vue'
import CrawlerSettingsModal from './components/CrawlerSettingsModal.vue'
import CrawlerImportModal from './components/CrawlerImportModal.vue'
import PosterDetailModal from './components/PosterDetailModal.vue'
import PosterGrid from './components/PosterGrid.vue'
import { useCrawlerStore } from './store'
import { useCrawlerApi } from './api'
import { paginate } from './utils'
import type { Poster } from './api'

const store = useCrawlerStore()
const api = useCrawlerApi()
const toast = useToast()
const { wall, filteredPosters, totalPages, wallSections } = storeToRefs(store)

const TIME_OPTIONS = [
  { value: '24h', label: '24 小时' },
  { value: '7d', label: '7 天' },
  { value: 'all', label: '全部' },
]
const EMBY_OPTIONS = [
  { value: 'all', label: '全部' },
  { value: 'in', label: '已入库' },
  { value: 'out', label: '未入库' },
]

const openChip = ref<'time' | 'emby' | 'section' | null>(null)

const timeLabel = computed(
  () => TIME_OPTIONS.find((o) => o.value === String(wall.value.filters.time))?.label ?? '全部',
)
const embyLabel = computed(
  () => EMBY_OPTIONS.find((o) => o.value === String(wall.value.filters.emby))?.label ?? '全部',
)
const sectionLabel = computed(() => wall.value.filters.section || '全部')

function toggleChip(key: 'time' | 'emby' | 'section'): void {
  openChip.value = openChip.value === key ? null : key
}
function pickTime(v: string): void {
  store.setWallFilter('time', v as 'all' | '24h' | '7d')
  openChip.value = null
}
function pickEmby(v: string): void {
  store.setWallFilter('emby', v as 'all' | 'in' | 'out')
  openChip.value = null
}
function pickSection(v: string): void {
  store.setWallFilter('section', v)
  openChip.value = null
}

// 点击外部关闭筛选器
function onDocClick(e: MouseEvent): void {
  const target = e.target as HTMLElement
  if (!target.closest('.filter-chip')) {
    openChip.value = null
  }
}

const { model: queryModel, flush: flushQuery } = useDebouncedSync(
  () => wall.value.filters.query,
  (v) => store.setWallFilter('query', v),
  300,
)

// 服务端分页后 wall.posters 只含当前页，故总数用服务端返回的全库命中数 wall.total。
const kpiTotal = computed(() => wall.value.total)
// 注意：24h 新增 / 已投递为“当前页内”的统计（服务端分页下无法从一页精确得出全局值）。
// 如需全局精确值，应由后端统计接口提供；此处保持轻量、仅反映当前页。
const kpiNew24h = computed(() => {
  const now = Date.now()
  return (wall.value.posters ?? []).filter((p) => now - p.ts < 86_400_000).length
})
const kpiDelivered = computed(
  () => (wall.value.posters ?? []).filter((p) => p.status === 'delivered').length,
)

const pageList = computed<Array<number | '…'>>(() => paginate(wall.value.page, totalPages.value))

function goto(p: number | '…'): void {
  if (p === '…') return
  store.setWallPage(p)
  if (typeof window !== 'undefined') {
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
}

async function onRefresh(): Promise<void> {
  await store.loadPosters(true)
  toast.success('已刷新海报墙')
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
  // 海报与设置并行加载：搜索 provider 不依赖用户先打开设置弹窗。
  void store.loadPosters()
  void store.loadSections()
  void store.loadSettings()
  document.addEventListener('click', onDocClick)
})
onBeforeUnmount(() => {
  store.dispose()
  document.removeEventListener('click', onDocClick)
})
</script>

<template>
  <div class="legacy-page-crawler">
    <main class="page" id="page-wall">
      <div class="page-inner">
        <div class="page-header">
          <div class="page-header-text">
            <h1 class="page-title">海报墙</h1>
            <div class="page-meta-row">
              <span class="meta-chip"
                ><b id="wallCount">{{ kpiTotal }}</b> 条</span
              >
              <span class="meta-divider"></span>
              <span class="meta-chip"
                ><b id="wallNew24h">{{ kpiNew24h }}</b> 24h 新增</span
              >
              <span class="meta-divider"></span>
              <span class="meta-chip success"
                ><b id="wallDelivered">{{ kpiDelivered }}</b> 已投递</span
              >
            </div>
          </div>
          <div class="page-header-actions">
            <router-link to="/admin/crawler/tasks" class="btn btn-secondary" id="btnGotoTasks">
              <Icon name="layers" />
              任务
            </router-link>
            <button class="btn btn-secondary" id="btnRefresh" type="button" @click="onRefresh">
              <Icon name="refresh" />
              刷新
            </button>
            <button
              class="btn btn-secondary"
              type="button"
              data-test="crawler-import-open"
              aria-label="导入 NSFW 数据"
              @click="openImport"
            >
              <Icon name="export" />
              导入数据
            </button>
            <button
              type="button"
              class="icon-btn"
              title="设置"
              aria-label="设置"
              @click="openSettings"
            >
              <Icon name="settings" />
            </button>
          </div>
        </div>

        <div class="filter-bar-compact">
          <div class="filter-search">
            <Icon name="search" />
            <input
              v-model="queryModel"
              id="searchInput"
              type="text"
              aria-label="搜索海报（标题 / 番号 / TID）"
              placeholder="搜索标题 / 番号 / TID..."
              autocomplete="off"
              spellcheck="false"
              @change="flushQuery"
              @keydown.enter.prevent="flushQuery"
            />
            <span class="kbd-hint">/</span>
          </div>

          <div
            class="filter-chip"
            data-filter="time"
            tabindex="0"
            role="button"
            :class="{ open: openChip === 'time', 'has-value': String(wall.filters.time) !== 'all' }"
            @click="toggleChip('time')"
            @keydown.enter.prevent="toggleChip('time')"
            @keydown.space.prevent="toggleChip('time')"
          >
            <span data-label>时间：{{ timeLabel }}</span>
            <Icon name="caret" class="caret" />
            <div class="popover" data-popover>
              <button
                v-for="opt in TIME_OPTIONS"
                :key="opt.value"
                class="popover-item"
                :class="{ active: String(wall.filters.time) === opt.value }"
                :data-value="opt.value"
                type="button"
                @click.stop="pickTime(opt.value)"
              >
                {{ opt.label }}
              </button>
            </div>
          </div>

          <div
            class="filter-chip"
            data-filter="emby"
            tabindex="0"
            role="button"
            :class="{ open: openChip === 'emby', 'has-value': String(wall.filters.emby) !== 'all' }"
            @click="toggleChip('emby')"
            @keydown.enter.prevent="toggleChip('emby')"
            @keydown.space.prevent="toggleChip('emby')"
          >
            <span data-label>Emby：{{ embyLabel }}</span>
            <Icon name="caret" class="caret" />
            <div class="popover" data-popover>
              <button
                v-for="opt in EMBY_OPTIONS"
                :key="opt.value"
                class="popover-item"
                :class="{ active: String(wall.filters.emby) === opt.value }"
                :data-value="opt.value"
                type="button"
                @click.stop="pickEmby(opt.value)"
              >
                {{ opt.label }}
              </button>
            </div>
          </div>

          <div
            class="filter-chip"
            data-filter="section"
            tabindex="0"
            role="button"
            :class="{ open: openChip === 'section', 'has-value': wall.filters.section !== '' }"
            @click="toggleChip('section')"
            @keydown.enter.prevent="toggleChip('section')"
            @keydown.space.prevent="toggleChip('section')"
          >
            <span data-label>板块：{{ sectionLabel }}</span>
            <Icon name="caret" class="caret" />
            <div class="popover" data-popover>
              <button
                class="popover-item"
                :class="{ active: wall.filters.section === '' }"
                data-value=""
                type="button"
                @click.stop="pickSection('')"
              >
                全部
              </button>
              <button
                v-for="opt in wallSections"
                :key="opt"
                class="popover-item"
                :class="{ active: wall.filters.section === opt }"
                :data-value="opt"
                type="button"
                @click.stop="pickSection(opt)"
              >
                {{ opt }}
              </button>
            </div>
          </div>
        </div>

        <PosterGrid v-if="filteredPosters.length > 0" @open="onOpen" @deliver="onDeliver" />

        <div v-else-if="!wall.loading" class="empty-state" id="wallEmpty">
          <svg
            fill="none"
            stroke="currentColor"
            stroke-width="1.5"
            viewBox="0 0 24 24"
            aria-hidden="true"
          >
            <rect x="3" y="3" width="18" height="18" rx="2" />
            <circle cx="9" cy="9" r="2" />
            <path d="M21 15l-5-5L5 21" />
          </svg>
          <h3>暂无内容</h3>
          <p>{{ wall.error || '试试切换时间范围、板块，或新建一条抓取任务' }}</p>
          <router-link
            v-if="!wall.error"
            :to="{ path: '/admin/crawler/tasks', query: { new: '1' } }"
            class="btn btn-primary btn-sm"
            id="btnEmptyNewTask"
            style="margin-top: 12px"
          >
            <Icon name="plus" />
            新建抓取任务
          </router-link>
        </div>

        <div v-if="wall.total > 0 && totalPages > 1" class="pager" id="pager">
          <button
            class="pager-btn"
            type="button"
            :disabled="wall.page <= 1"
            aria-label="上一页"
            @click="goto(wall.page - 1)"
          >
            ‹
          </button>
          <template v-for="(p, i) in pageList" :key="i">
            <button
              v-if="p !== '…'"
              class="pager-btn"
              type="button"
              :class="{ active: p === wall.page }"
              @click="goto(p)"
            >
              {{ p }}
            </button>
            <span v-else class="pager-ellipsis">…</span>
          </template>
          <button
            class="pager-btn"
            type="button"
            :disabled="wall.page >= totalPages"
            aria-label="下一页"
            @click="goto(wall.page + 1)"
          >
            ›
          </button>
          <span class="pager-info">共 {{ wall.total }} 条 · {{ totalPages }} 页</span>
        </div>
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
      @close="onClose"
      @deliver="onDeliverFromModal"
      @refresh="onRefreshExternalMeta"
    />
  </div>
</template>

<style scoped>
/* poster 详情弹层私有样式（从 crawler.css modals 段迁入，去 .legacy-page-crawler 前缀）。
   .modal-overlay/.modal/.modal-close|header|body|footer 容器与 @keyframes modalIn 仍由 crawler.css 全局提供（多 modal 共享）。 */
/* page-header meta-row 统计 chips 私有样式（从 crawler.css base 段迁入）。 */
.meta-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.meta-chip b {
  color: var(--text);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  font-size: var(--fs-md);
}
.meta-chip.success b {
  color: var(--state-success);
}
.meta-chip.warn b {
  color: var(--state-warning);
}
.meta-chip.danger b {
  color: var(--state-error);
}
.meta-chip.muted b {
  color: var(--faint);
}
.meta-divider {
  width: 3px;
  height: 3px;
  border-radius: 50%;
  background: var(--faint);
  opacity: 0.6;
}
.modal-poster {
  max-width: 960px;
}
.poster-modal-body {
  display: grid;
  grid-template-columns: 360px 1fr;
  min-height: 480px;
}
.poster-modal-img {
  background: #000;
  overflow: hidden;
  aspect-ratio: 2 / 3;
}
.poster-modal-img img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.poster-modal-info {
  padding: 28px 28px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  overflow-y: auto;
  position: relative;
}
.poster-modal-meta {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.poster-modal-title {
  font-size: 22px;
  font-weight: 600;
  line-height: 1.35;
  color: var(--text);
}
.poster-modal-desc {
  font-size: var(--fs-md);
  color: var(--muted);
  line-height: 1.7;
}
.poster-modal-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.poster-modal-info-row {
  display: flex;
  justify-content: space-between;
  padding: 8px 0;
  border-top: 1px solid var(--border);
  font-size: var(--fs-base);
}
.meta-k {
  color: var(--muted);
}
.meta-v {
  color: var(--text);
  font-family: 'SF Mono', ui-monospace, monospace;
  font-variant-numeric: tabular-nums;
}
.poster-modal-actions {
  margin-top: auto;
  padding-top: 16px;
  padding-bottom: 4px;
  display: flex;
  gap: 10px;
  position: sticky;
  bottom: 0;
  background: linear-gradient(to top, var(--glass-bg-strong) 70%, transparent);
}
.poster-modal-actions .btn {
  flex: 1;
}
@media (max-width: 720px) {
  .poster-modal-body {
    grid-template-columns: 1fr;
  }
  .poster-modal-img {
    aspect-ratio: 3/4;
  }
}
/* filter-bar-compact 紧凑过滤条 + pager-btn 分页按钮私有样式（从 crawler.css forms/responsive 段迁入）。
   .filter-search 输入框 / .pager|.pager-info 容器基样仍由 crawler.css 全局提供（多组件共享），
   本块内 .filter-bar-compact .filter-search responsive 覆盖经 scoped data-v 提特异性胜出。 */
.filter-bar-compact {
  position: relative;
  z-index: var(--z-filter-bar);
  display: flex;
  gap: 10px;
  align-items: center;
  margin-bottom: 22px;
  flex-wrap: wrap;
}
.pager-btn {
  position: relative;
  min-width: 36px;
  height: 36px;
  padding: 0 10px;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text);
  font-size: var(--fs-base);
  transition: all var(--motion-fast) var(--easing);
}
.pager-btn::after {
  content: '';
  position: absolute;
  inset: -6px;
}
.pager-btn:hover:not(:disabled):not(.active) {
  background: rgba(255, 255, 255, 0.08);
  border-color: var(--border-strong);
}
.pager-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}
.pager-btn.active {
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  border-color: transparent;
  color: var(--text-on-accent);
  font-weight: 600;
}
.pager-ellipsis {
  color: var(--muted);
  padding: 0 4px;
}
@media (min-width: 768px) and (max-width: 1024px) {
  .filter-bar-compact {
    flex-wrap: wrap;
  }
  .filter-bar-compact .filter-search {
    flex-basis: 100%;
    min-width: 0;
  }
}
@media (max-width: 768px) {
  .filter-bar-compact {
    gap: 8px;
  }
}
</style>
